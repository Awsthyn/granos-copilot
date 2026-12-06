"""Choosing the producer a written name designates. Shared by the P2 agent and P3 extraction."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.agent_data import ProductorCandidate, find_productores


def resolve_candidates(candidates: list[ProductorCandidate]) -> ProductorCandidate | None:
    """The one producer the name designates, or None when it is not unequivocal.

    An exact name wins; otherwise a single producer whose name contains the text. Fuzzy
    (trigram) matches are never chosen: a typo could point at another producer.
    """
    exact = [c for c in candidates if c.match == "exacta"]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    contains = [c for c in candidates if c.match == "contiene"]
    return contains[0] if len(contains) == 1 else None


async def search_productores(
    sessions: async_sessionmaker[AsyncSession], nombre: str
) -> list[ProductorCandidate]:
    """Producers matching a name (exact, contains or similar), for the reviewer to pick from."""
    async with sessions() as session:
        return await find_productores(session, nombre)
