"""Feedback on agent answers, the usage report, the brief history and producer search (web:
/chat, /uso, /informes, /bandeja). Read-only except POST /feedback."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.routers.deps import get_sessions, get_today
from app.services.productor_match import search_productores
from app.services.usage import (
    Feedback,
    UnknownRunError,
    list_briefs,
    save_feedback,
    usage_report,
)

router = APIRouter(tags=["usage"])

Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)]


@router.post("/feedback", status_code=status.HTTP_204_NO_CONTENT, summary="Rate an answer")
async def feedback(sessions: Sessions, body: Feedback) -> None:
    """👍 / 👎 on an agent answer, with an optional comment. Voting again replaces it."""
    try:
        await save_feedback(sessions, body)
    except UnknownRunError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no existe esa respuesta") from None


@router.get("/metrics/usage", summary="Usage report for the business follow-up")
async def usage(
    sessions: Sessions,
    today: Annotated[date, Depends(get_today)],
    dias: Annotated[int, Query(ge=1, le=365)] = 30,
) -> dict[str, Any]:
    return await usage_report(sessions, today=today, dias=dias)


@router.get("/briefs", summary="Brief history, newest first (read-only, no LLM call)")
async def briefs(
    sessions: Sessions, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> list[dict[str, Any]]:
    return await list_briefs(sessions, limit)


@router.get("/productores", summary="Search producers by name (for the review form)")
async def productores(
    sessions: Sessions, q: Annotated[str, Query(min_length=2, max_length=120)]
) -> list[dict[str, Any]]:
    """Exact, contained or similar names (case and accents ignored), best first. Each result
    says how it matched: the reviewer picks, the system never guesses."""
    return [
        {
            "id": c.id,
            "razon_social": c.razon_social,
            "localidad": c.localidad,
            "provincia": c.provincia,
            "match": c.match,
        }
        for c in await search_productores(sessions, q)
    ]
