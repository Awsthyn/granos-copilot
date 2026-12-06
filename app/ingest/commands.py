"""Ingestion commands: each loads one source idempotently (upsert) and reports counts."""

import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx2
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.domain_config import RangosConfig
from app.ingest import a3, normas
from app.ingest.demo import DEFAULT_SEED, generate
from app.ingest.estimaciones import iter_estimaciones
from app.ingest.precios import (
    PrecioRow,
    drop_excluded,
    load_exclusions,
    merge_rows,
    parse_granosar_historico,
    parse_granosar_pizarra_usd,
    read_precios_csv,
    write_precios_csv,
)
from app.llm.base import Embedder, EmbedTask
from app.llm.errors import QuotaExceededError
from app.repositories import ingest as repo
from app.repositories import normas as normas_repo
from app.repositories.data_quality import CheckResult, run_checks

GRANOSAR_BASE_URL = "https://granosar.lfcaucino.workers.dev/api/v1"
HTTP_TIMEOUT_SECONDS = 30.0


def _counts(result: repo.UpsertResult) -> str:
    return f"{result.inserted} nuevas, {result.updated} actualizadas"


async def load_estimaciones(sessions: async_sessionmaker[AsyncSession], path: Path) -> str:
    rows = await asyncio.to_thread(lambda: list(iter_estimaciones(path)))
    async with sessions.begin() as session:
        result = await repo.upsert_estimaciones(session, rows)
    return f"estimaciones: {len(rows)} filas leídas, {_counts(result)}"


async def load_precios(sessions: async_sessionmaker[AsyncSession], path: Path) -> str:
    exclusions = await asyncio.to_thread(load_exclusions)
    rows, skipped = drop_excluded(await asyncio.to_thread(read_precios_csv, path), exclusions)
    async with sessions.begin() as session:
        result = await repo.upsert_precios(session, rows)
        deleted = await repo.delete_precios(session, [e.key for e in exclusions])
    return (
        f"precios: {len(rows) + skipped} filas leídas, {_counts(result)}; "
        f"{skipped} excluida(s) por config/precios_excluidos.yaml, {deleted} borrada(s) de la base"
    )


async def load_demo(sessions: async_sessionmaker[AsyncSession], seed: int = DEFAULT_SEED) -> str:
    dataset = generate(seed)
    async with sessions.begin() as session:
        productores = await repo.upsert_productores(session, dataset.productores)
        operaciones = await repo.upsert_operaciones(session, dataset.operaciones)
    return (
        f"demo (semilla {seed}, DATOS FICTICIOS): "
        f"{len(dataset.productores)} productores ({productores.inserted} nuevos, "
        f"{productores.updated} actualizados), {len(dataset.operaciones)} operaciones "
        f"({operaciones.inserted} nuevas, {operaciones.updated} actualizadas)"
    )


def _merge_into_csv(path: Path, new_rows: Sequence[PrecioRow]) -> list[PrecioRow]:
    existing, _ = drop_excluded(read_precios_csv(path) if path.exists() else [], load_exclusions())
    merged = merge_rows(existing, new_rows)
    write_precios_csv(path, merged)
    return merged


async def download_pizarra(path: Path, dias: int) -> str:
    """Fetch the granos.ar pizarra history and merge it into the price CSV (no DB writes)."""
    async with httpx2.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as http:
        response = await http.get(f"{GRANOSAR_BASE_URL}/pizarra/historico", params={"dias": dias})
        response.raise_for_status()
        new_rows = parse_granosar_historico(response.json())
    new_rows, skipped = drop_excluded(new_rows, await asyncio.to_thread(load_exclusions))
    merged = await asyncio.to_thread(_merge_into_csv, path, new_rows)
    return (
        f"pizarra granos.ar: {len(new_rows)} precios descargados ({skipped} excluido(s) por "
        f"config/precios_excluidos.yaml); {path} tiene {len(merged)} filas. "
        "Cargalos con `python -m app.ingest precios`."
    )


@dataclass(frozen=True, slots=True)
class FuturesCapture:
    rows: list[PrecioRow]
    result: repo.UpsertResult
    dispo_vs_pizarra: list[str]


def _dispo_comparison(
    rows: Sequence[PrecioRow], pizarra_fecha: date, pizarra_usd: dict[str, Decimal]
) -> list[str]:
    """Sanity print: DISPO settlement vs granos.ar pizarra USD. Informative, not a pass/fail."""
    lines: list[str] = []
    for row in rows:
        reference = pizarra_usd.get(row.grano)
        if row.posicion != "DISPO" or reference is None:
            continue
        diff = (row.precio - reference) / reference * 100
        lines.append(
            f"{row.grano}: DISPO {row.fecha} {row.precio} USD/t vs pizarra {pizarra_fecha} "
            f"{reference} USD/t ({diff:+.1f}%)"
        )
    return lines


async def capture_futures(
    sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> FuturesCapture:
    async with httpx2.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as http:
        client = a3.A3Client(settings, http)
        ajustes = await client.settlements(await client.list_futures())
        pizarra = await http.get(f"{GRANOSAR_BASE_URL}/pizarra")
        pizarra.raise_for_status()
        pizarra_fecha, pizarra_usd = parse_granosar_pizarra_usd(pizarra.json())
    rows = [
        PrecioRow(
            fecha=ajuste.fecha,
            grano=ajuste.grano,  # pyright: ignore[reportArgumentType]
            tipo="futuro",
            plaza=a3.PLAZA,
            posicion=ajuste.posicion,
            precio=ajuste.precio,
            moneda="USD",
            fuente=a3.FUENTE,
            es_ilustrativo=False,
        )
        for ajuste in ajustes
    ]
    async with sessions.begin() as session:
        result = await repo.upsert_precios(session, rows)
    return FuturesCapture(rows, result, _dispo_comparison(rows, pizarra_fecha, pizarra_usd))


async def run_quality_checks(
    sessions: async_sessionmaker[AsyncSession], rangos: RangosConfig
) -> list[CheckResult]:
    async with sessions() as session:
        return await run_checks(session, rangos.ranges)


def format_checks(results: Sequence[CheckResult]) -> str:
    """Plain-text table: check, status, affected rows, one example."""
    headers = ("chequeo", "estado", "filas", "ejemplo")
    table = [
        (r.name, "OK" if r.ok else "FALLA", str(r.affected), r.example or "-") for r in results
    ]
    widths = [max(len(h), *(len(row[i]) for row in table)) for i, h in enumerate(headers[:3])]
    lines = [
        "  ".join(h.ljust(w) for h, w in zip(headers[:3], widths, strict=True)) + "  " + headers[3]
    ]
    lines.append("  ".join("-" * w for w in widths) + "  " + "-" * 7)
    for row in table:
        cells = "  ".join(c.ljust(w) for c, w in zip(row[:3], widths, strict=True))
        lines.append(f"{cells}  {row[3]}")
    failed = sum(1 for r in results if not r.ok)
    lines.append("")
    lines.append(
        "Todos los chequeos OK."
        if failed == 0
        else f"{failed} chequeo(s) con problemas. Revisá los ejemplos."
    )
    return "\n".join(lines)


def format_futures(capture: FuturesCapture) -> str:
    lines = [
        f"futuros A3: {len(capture.rows)} ajustes ({capture.result.inserted} nuevos, "
        f"{capture.result.updated} actualizados)"
    ]
    lines += [
        f"  {r.grano:<7} {r.posicion:<6} {r.fecha}  {r.precio:>8} USD/t"
        for r in sorted(capture.rows, key=lambda r: (r.grano, r.posicion or ""))
    ]
    if capture.dispo_vs_pizarra:
        lines.append("Control DISPO vs pizarra (informativo):")
        lines += [f"  {line}" for line in capture.dispo_vs_pizarra]
    return "\n".join(lines)


EMBED_BATCH = 50  # chunks per embed call and per commit: a quota stop loses at most one batch


@dataclass(frozen=True, slots=True)
class NormasLoad:
    archivos: int
    nuevos: int
    rechunkeados: int
    embebidos: int
    counts: normas_repo.NormasCounts
    cuota_agotada: bool


def _read_pdf(path: Path) -> tuple[str, list[normas.ChunkDraft]]:
    pages = normas.extract_pages(path)
    sha256 = hashlib.sha256("\f".join(pages).encode("utf-8")).hexdigest()
    return sha256, normas.chunk_pages(pages)


async def load_normas(
    sessions: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    directory: Path,
    batch_size: int = EMBED_BATCH,
) -> NormasLoad:
    """Chunk every PDF in `directory` (metadata from FUENTES.md) and embed pending chunks.

    Idempotent: an unchanged PDF keeps its chunks and embeddings. Resumable: only chunks with
    a NULL embedding are sent, one committed batch at a time, so a quota stop can be re-run.
    """
    fuentes = await asyncio.to_thread(normas.parse_fuentes, directory / "FUENTES.md")
    pdfs = await asyncio.to_thread(lambda: sorted(directory.glob("*.pdf")))
    sin_fuente = [pdf.name for pdf in pdfs if pdf.name not in fuentes]
    sin_pdf = sorted(set(fuentes) - {pdf.name for pdf in pdfs})
    if sin_fuente or sin_pdf:
        raise normas.FuentesError(
            f"FUENTES.md and {directory} disagree: PDFs without metadata {sin_fuente}, "
            f"metadata without PDF {sin_pdf}"
        )

    nuevos = rechunkeados = 0
    for pdf in pdfs:
        sha256, drafts = await asyncio.to_thread(_read_pdf, pdf)
        async with sessions.begin() as session:
            sync = await normas_repo.sync_documento(session, fuentes[pdf.name], sha256)
            if sync.rechunk:
                await normas_repo.insert_chunks(session, sync.documento_id, drafts)
        nuevos += sync.created
        rechunkeados += sync.rechunk and not sync.created

    embebidos = 0
    cuota_agotada = False
    while True:
        async with sessions() as session:
            pending = await normas_repo.pending_embeddings(session, batch_size)
        if not pending:
            break
        texts = [normas.embedding_text(c.titulo_documento, c.seccion, c.texto) for c in pending]
        try:
            vectors = await embedder.embed(texts, EmbedTask.DOCUMENT)
        except QuotaExceededError:
            cuota_agotada = True
            break
        async with sessions.begin() as session:
            await normas_repo.set_embeddings(
                session, [(c.id, v) for c, v in zip(pending, vectors, strict=True)]
            )
        embebidos += len(pending)

    async with sessions() as session:
        totals = await normas_repo.counts(session)
    return NormasLoad(len(pdfs), nuevos, rechunkeados, embebidos, totals, cuota_agotada)


def format_normas(load: NormasLoad) -> str:
    c = load.counts
    lines = [
        f"normas: {load.archivos} PDF leídos ({load.nuevos} nuevos, "
        f"{load.rechunkeados} con texto cambiado y re-chunkeados), "
        f"{load.embebidos} embeddings nuevos en esta corrida",
        f"en la base: {c.documentos} documentos, {c.chunks} chunks "
        f"({c.tablas} marcados como tabla), {c.con_embedding} con embedding",
    ]
    if load.cuota_agotada:
        lines.append(
            f"CUOTA AGOTADA: faltan {c.chunks - c.con_embedding} embeddings. "
            "Volvé a correr el mismo comando más tarde: retoma desde los pendientes."
        )
    return "\n".join(lines)
