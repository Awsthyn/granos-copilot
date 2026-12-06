"""Choosing the producer a written name designates. Shared by the P2 agent and P3 extraction."""

from app.repositories.agent_data import ProductorCandidate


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
