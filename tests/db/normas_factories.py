"""Plant fictional regulation documents and chunks with chosen embeddings."""

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Documento
from app.llm.base import EMBEDDING_DIMENSIONS, EmbedTask
from app.llm.fake import hash_embedding


def query_vector(query: str) -> list[float]:
    """What FakeProvider returns for `query` as a search: a chunk stored with it scores 1.0."""
    return hash_embedding(query, EmbedTask.QUERY, EMBEDDING_DIMENSIONS)


def unrelated_vector(seed: str) -> list[float]:
    """A pseudo-random unit vector: its cosine with any query vector is close to 0."""
    return hash_embedding(f"unrelated:{seed}", EmbedTask.DOCUMENT, EMBEDDING_DIMENSIONS)


async def add_documento(
    session: AsyncSession, cita: str, granos: list[str], *, archivo: str | None = None
) -> Documento:
    documento = Documento(
        archivo=archivo or f"{cita}.pdf",
        titulo=f"{cita} (ficticia, solo para tests)",
        cita=cita,
        organismo="Organismo de prueba",
        url_fuente="https://example.org/test.pdf",
        version="v1",
        fecha_descarga=date(2026, 12, 5),
        granos=granos,
        sha256="0" * 64,
    )
    session.add(documento)
    await session.flush()
    return documento


async def add_chunk(
    session: AsyncSession,
    documento: Documento,
    embedding: list[float],
    *,
    orden: int = 0,
    seccion: str = "1",
    paginas: tuple[int, int] = (1, 1),
    texto: str = "Texto ficticio de la norma.",
    es_tabla: bool = False,
) -> Chunk:
    chunk = Chunk(
        documento_id=documento.id,
        orden=orden,
        seccion=seccion,
        pagina_desde=paginas[0],
        pagina_hasta=paginas[1],
        texto=texto,
        es_tabla=es_tabla,
        embedding=embedding,
    )
    session.add(chunk)
    await session.flush()
    return chunk
