"""search_normas: semantic search over the ingested regulations, with a relevance floor."""

from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import GRANOS
from app.db.session import read_only_session
from app.llm.base import Embedder, EmbedTask
from app.repositories import normas as repo

# Cosine similarity below which a passage is not considered an answer. Calibrated on
# 2026-12-05 with real Gemini embeddings of data/normas/ (16 questions, see ADR-010):
# on-topic questions scored 0.690-0.788, clearly off-topic ones 0.554-0.622. Questions next
# to the domain (today's price, "should I sell?") score like on-topic ones: the threshold
# does not stop them; the prompt and the citation check do.
MIN_SCORE = 0.65
DEFAULT_K = 5
MAX_K = 10

NOT_FOUND_MESSAGE = (
    "No encontré nada sobre eso en las normas cargadas. "
    "Probá reformular la pregunta con los términos de la norma "
    "(por ejemplo, el rubro de calidad o el artículo del reglamento)."
)


class Pasaje(BaseModel):
    chunk_id: int
    titulo: str
    cita: str
    seccion: str
    pagina_desde: int
    pagina_hasta: int
    texto: str
    score: float

    @property
    def paginas(self) -> str:
        if self.pagina_desde == self.pagina_hasta:
            return f"p. {self.pagina_desde}"
        return f"pp. {self.pagina_desde}-{self.pagina_hasta}"


@dataclass(frozen=True, slots=True)
class SearchResult:
    pasajes: list[Pasaje]  # only passages at or above the floor, best first
    mejor_score: float | None  # best score seen, even when below the floor

    @property
    def encontrado(self) -> bool:
        return bool(self.pasajes)


async def search_normas(
    sessions: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    query: str,
    grano: str | None = None,
    k: int = DEFAULT_K,
    min_score: float = MIN_SCORE,
) -> SearchResult:
    """Embed `query` (query task), fetch the `k` nearest non-table chunks, drop weak ones."""
    if grano is not None and grano not in GRANOS:
        raise ValueError(f"unknown grano {grano!r}; expected one of {GRANOS}")
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}")
    [vector] = await embedder.embed([query], EmbedTask.QUERY)
    async with read_only_session(sessions) as session:
        hits = await repo.nearest_chunks(session, vector, k, grano=grano)
    pasajes = [
        Pasaje(
            chunk_id=hit.chunk_id,
            titulo=hit.titulo,
            cita=hit.cita,
            seccion=hit.seccion,
            pagina_desde=hit.pagina_desde,
            pagina_hasta=hit.pagina_hasta,
            texto=hit.texto,
            score=round(hit.score, 4),
        )
        for hit in hits
    ]
    return SearchResult(
        pasajes=[p for p in pasajes if p.score >= min_score],
        mejor_score=max((p.score for p in pasajes), default=None),
    )
