from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Chunk
from app.ingest import commands, normas
from app.llm.base import EmbedTask
from app.llm.errors import QuotaExceededError
from app.llm.fake import FakeProvider
from app.services.normas_search import MIN_SCORE, search_normas
from tests.db.normas_factories import add_chunk, add_documento, query_vector, unrelated_vector

Sessions = async_sessionmaker[AsyncSession]
QUERY = "¿Cómo se determina la humedad?"


async def test_search_filters_by_grain_and_keeps_general_documents(sessions: Sessions) -> None:
    """Protects the grain filter; rejects maize rules in a soy answer or losing general rules."""
    vector = query_vector(QUERY)
    async with sessions.begin() as session:
        await add_chunk(session, await add_documento(session, "Norma Soja", ["soja"]), vector)
        await add_chunk(session, await add_documento(session, "Norma Maiz", ["maiz"]), vector)
        await add_chunk(session, await add_documento(session, "Reglamento General", []), vector)

    soja = await search_normas(sessions, FakeProvider(), QUERY, grano="soja")
    todos = await search_normas(sessions, FakeProvider(), QUERY)

    assert sorted(p.cita for p in soja.pasajes) == ["Norma Soja", "Reglamento General"]
    assert sorted(p.cita for p in todos.pasajes) == [
        "Norma Maiz",
        "Norma Soja",
        "Reglamento General",
    ]
    assert all(p.score == pytest.approx(1.0) for p in soja.pasajes)


async def test_table_chunks_are_not_retrieved(sessions: Sessions) -> None:
    """Protects ADR-010; rejects answering shrink values from scrambled table text."""
    vector = query_vector(QUERY)
    async with sessions.begin() as session:
        documento = await add_documento(session, "Norma Soja", ["soja"])
        await add_chunk(session, documento, vector, orden=0, texto="prosa")
        await add_chunk(session, documento, vector, orden=1, texto="14,1 0,69", es_tabla=True)

    result = await search_normas(sessions, FakeProvider(), QUERY)

    assert [p.texto for p in result.pasajes] == ["prosa"]


async def test_below_threshold_returns_nothing(sessions: Sessions) -> None:
    """Protects 'no encontré'; rejects passing weakly related passages off as an answer."""
    async with sessions.begin() as session:
        documento = await add_documento(session, "Norma Soja", ["soja"])
        await add_chunk(session, documento, unrelated_vector("a"))

    result = await search_normas(sessions, FakeProvider(), QUERY)

    assert not result.encontrado
    assert result.mejor_score is not None
    assert result.mejor_score < MIN_SCORE


# --- ingestion ---------------------------------------------------------------------------

FUENTES = """## a.pdf
- titulo: Norma ficticia A
- cita: Norma A
- organismo: Organismo de prueba
- url_fuente: https://example.org/a.pdf
- version: v1
- fecha_descarga: 2026-12-05
- granos: soja

## b.pdf
- titulo: Reglamento ficticio B
- cita: Reglamento B
- organismo: Organismo de prueba
- url_fuente: https://example.org/b.pdf
- version: v1
- fecha_descarga: 2026-12-05
"""

PDF_PAGES = {
    "a.pdf": ["1. OBJETO\nTexto uno.", "2. RUBROS\nTexto dos.\n3. TOLERANCIAS\nTexto tres."],
    "b.pdf": ["Artículo 1.- Alcance\nTexto.", "Artículo 2.- Horario\nTexto."],
}


class QuotaAfter:
    """Embedder that works for `calls` batches and then reports an exhausted quota."""

    def __init__(self, calls: int) -> None:
        self._left = calls
        self._inner = FakeProvider()

    @property
    def embed_model(self) -> str:
        return "fake-embed"

    async def embed(self, texts: Sequence[str], task: EmbedTask) -> list[list[float]]:
        if self._left == 0:
            raise QuotaExceededError("429 (simulated)")
        self._left -= 1
        return await self._inner.embed(texts, task)


def _pages_from(pages: dict[str, list[str]]) -> Callable[[Path], list[str]]:
    return lambda path: pages[path.name]


@pytest.fixture
def normas_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "FUENTES.md").write_text(FUENTES, encoding="utf-8")
    for name in PDF_PAGES:
        (tmp_path / name).write_bytes(b"%PDF-stub")
    monkeypatch.setattr(normas, "extract_pages", _pages_from(PDF_PAGES))
    return tmp_path


async def _chunk_ids(sessions: Sessions) -> list[int]:
    async with sessions() as session:
        return list(await session.scalars(select(Chunk.id).order_by(Chunk.id)))


async def test_ingest_resumes_after_quota_without_redoing_work(
    sessions: Sessions, normas_dir: Path
) -> None:
    """Protects resumable ingestion; rejects re-chunking or re-embedding done work on retry."""
    first = await commands.load_normas(sessions, QuotaAfter(calls=1), normas_dir, batch_size=2)
    ids_after_first = await _chunk_ids(sessions)
    second = await commands.load_normas(sessions, FakeProvider(), normas_dir, batch_size=2)

    assert first.cuota_agotada
    assert (first.embebidos, first.counts.chunks) == (2, 5)
    assert not second.cuota_agotada
    assert (second.nuevos, second.rechunkeados, second.embebidos) == (0, 0, 3)
    assert second.counts.con_embedding == 5
    assert await _chunk_ids(sessions) == ids_after_first


async def test_ingest_rechunks_only_a_changed_document(
    sessions: Sessions, normas_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protects idempotency; rejects stale chunks of an edited PDF or re-embedding the rest."""
    await commands.load_normas(sessions, FakeProvider(), normas_dir)
    changed = {**PDF_PAGES, "a.pdf": ["1. OBJETO\nTexto nuevo."]}
    monkeypatch.setattr(normas, "extract_pages", _pages_from(changed))

    rerun = await commands.load_normas(sessions, FakeProvider(), normas_dir)

    assert (rerun.rechunkeados, rerun.embebidos) == (1, 1)
    assert (rerun.counts.documentos, rerun.counts.chunks) == (2, 3)


async def test_ingest_refuses_a_pdf_without_metadata(sessions: Sessions, normas_dir: Path) -> None:
    """Protects source traceability; rejects ingesting a PDF that FUENTES.md doesn't describe."""
    (normas_dir / "c.pdf").write_bytes(b"%PDF-stub")

    with pytest.raises(normas.FuentesError, match=r"c\.pdf"):
        await commands.load_normas(sessions, FakeProvider(), normas_dir)
