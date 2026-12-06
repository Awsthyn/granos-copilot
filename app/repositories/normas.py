"""Storage and similarity search of regulation documents and their chunks (RAG, P2)."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Documento
from app.ingest.normas import ChunkDraft, FuenteDocumento


@dataclass(frozen=True, slots=True)
class DocumentoSync:
    documento_id: int
    created: bool
    rechunk: bool  # new document or changed text: its chunks must be (re)written


@dataclass(frozen=True, slots=True)
class PendingChunk:
    id: int
    titulo_documento: str
    seccion: str
    texto: str


@dataclass(frozen=True, slots=True)
class ChunkHit:
    chunk_id: int
    titulo: str
    cita: str
    seccion: str
    pagina_desde: int
    pagina_hasta: int
    texto: str
    score: float  # cosine similarity, 1 - cosine distance


@dataclass(frozen=True, slots=True)
class NormasCounts:
    documentos: int
    chunks: int
    con_embedding: int
    tablas: int


async def sync_documento(
    session: AsyncSession, fuente: FuenteDocumento, sha256: str
) -> DocumentoSync:
    """Insert or update a document by file name. Metadata always follows FUENTES.md; the
    chunks are deleted when the extracted text changed (they and their embeddings are stale)."""
    documento = await session.scalar(select(Documento).where(Documento.archivo == fuente.archivo))
    created = documento is None
    if documento is None:
        documento = Documento(archivo=fuente.archivo, sha256=sha256)
        session.add(documento)
    rechunk = created or documento.sha256 != sha256
    documento.titulo = fuente.titulo
    documento.cita = fuente.cita
    documento.organismo = fuente.organismo
    documento.url_fuente = fuente.url_fuente
    documento.version = fuente.version
    documento.fecha_descarga = fuente.fecha_descarga
    documento.granos = list(fuente.granos)
    documento.sha256 = sha256
    await session.flush()
    if rechunk and not created:
        await session.execute(delete(Chunk).where(Chunk.documento_id == documento.id))
    return DocumentoSync(documento.id, created=created, rechunk=rechunk)


async def insert_chunks(
    session: AsyncSession, documento_id: int, drafts: Sequence[ChunkDraft]
) -> None:
    session.add_all(
        Chunk(
            documento_id=documento_id,
            orden=orden,
            seccion=draft.seccion,
            pagina_desde=draft.pagina_desde,
            pagina_hasta=draft.pagina_hasta,
            texto=draft.texto,
            es_tabla=draft.es_tabla,
        )
        for orden, draft in enumerate(drafts)
    )
    await session.flush()


async def pending_embeddings(session: AsyncSession, limit: int) -> list[PendingChunk]:
    """Chunks still without an embedding, in a stable order (what a resumed run picks up)."""
    statement = (
        select(Chunk.id, Documento.titulo, Chunk.seccion, Chunk.texto)
        .join(Documento, Documento.id == Chunk.documento_id)
        .where(Chunk.embedding.is_(None))
        .order_by(Chunk.documento_id, Chunk.orden)
        .limit(limit)
    )
    return [PendingChunk(*row) for row in await session.execute(statement)]


async def set_embeddings(session: AsyncSession, vectors: Sequence[tuple[int, list[float]]]) -> None:
    for chunk_id, vector in vectors:
        chunk = await session.get_one(Chunk, chunk_id)
        chunk.embedding = vector
    await session.flush()


async def nearest_chunks(
    session: AsyncSession,
    vector: Sequence[float],
    k: int,
    *,
    grano: str | None = None,
    include_tables: bool = False,
) -> list[ChunkHit]:
    """The `k` most similar embedded chunks by cosine distance (HNSW index).

    `grano` keeps documents tagged with that grain plus general ones (no grains tagged).
    Table chunks are left out unless asked for: their extracted text is unreliable (ADR-010).
    """
    # With a WHERE clause, a plain HNSW scan can return fewer than k rows; iterative scans
    # keep walking the graph until k rows pass the filter, in exact distance order.
    await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    distance = Chunk.embedding.cosine_distance(vector)
    statement = (
        select(
            Chunk.id,
            Documento.titulo,
            Documento.cita,
            Chunk.seccion,
            Chunk.pagina_desde,
            Chunk.pagina_hasta,
            Chunk.texto,
            distance.label("distance"),
        )
        .join(Documento, Documento.id == Chunk.documento_id)
        .where(Chunk.embedding.is_not(None))
        .order_by(distance)
        .limit(k)
    )
    if not include_tables:
        statement = statement.where(Chunk.es_tabla.is_(False))
    if grano is not None:
        statement = statement.where(
            or_(Documento.granos.contains([grano]), func.cardinality(Documento.granos) == 0)
        )
    rows = await session.execute(statement)
    return [
        ChunkHit(
            chunk_id=row.id,
            titulo=row.titulo,
            cita=row.cita,
            seccion=row.seccion,
            pagina_desde=row.pagina_desde,
            pagina_hasta=row.pagina_hasta,
            texto=row.texto,
            score=1.0 - float(row.distance),
        )
        for row in rows
    ]


async def counts(session: AsyncSession) -> NormasCounts:
    documentos = await session.scalar(select(func.count()).select_from(Documento)) or 0
    row = (
        await session.execute(
            select(
                func.count(),
                func.count(Chunk.embedding),
                func.count().filter(Chunk.es_tabla),
            ).select_from(Chunk)
        )
    ).one()
    return NormasCounts(documentos, chunks=row[0], con_embedding=row[1], tablas=row[2])
