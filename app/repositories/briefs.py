"""Storage of generated daily briefs."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Brief


async def latest_for_date(session: AsyncSession, brief_date: date) -> Brief | None:
    """Most recent brief generated for `brief_date` (a forced regeneration wins)."""
    statement = (
        select(Brief)
        .where(Brief.brief_date == brief_date)
        .order_by(Brief.created_at.desc(), Brief.id.desc())
        .limit(1)
    )
    return await session.scalar(statement)


async def save(session: AsyncSession, brief: Brief) -> Brief:
    session.add(brief)
    await session.flush()
    return brief


async def list_recent(session: AsyncSession, limit: int) -> list[Brief]:
    """Newest first; a forced regeneration shows as one more row of the same day."""
    statement = select(Brief).order_by(Brief.created_at.desc(), Brief.id.desc()).limit(limit)
    return list(await session.scalars(statement))
