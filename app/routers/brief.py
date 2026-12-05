"""P1: daily market brief, called by n8n every business day."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.routers.deps import get_brief_llm_factory, get_sessions, get_today, require_brief_token
from app.services.daily_brief import DailyBriefResponse, LLMFactory, get_daily_brief
from app.services.market_snapshot import NoMarketDataError

router = APIRouter(prefix="/brief", tags=["brief"], dependencies=[Depends(require_brief_token)])


@router.get("/daily", summary="Today's market brief (generated once per day)")
async def daily_brief(
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
    llm_factory: Annotated[LLMFactory, Depends(get_brief_llm_factory)],
    today: Annotated[date, Depends(get_today)],
    force: Annotated[bool, Query(description="Regenerate even if today's brief exists.")] = False,
) -> DailyBriefResponse:
    """Return today's brief. The first call of the day generates and stores it; later calls
    return the stored one (no LLM call) unless `force=true`."""
    try:
        return await get_daily_brief(sessions, llm_factory, today, force=force)
    except NoMarketDataError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "no prices loaded; run the ingestion first"
        ) from None
