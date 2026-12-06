"""DB access for agent feedback and the usage report (GET /metrics/usage)."""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Date, cast, func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AgentFeedback, AgentRun, Brief, LLMCall


async def run_exists(session: AsyncSession, run_id: int) -> bool:
    return await session.scalar(select(AgentRun.id).where(AgentRun.id == run_id)) is not None


async def upsert_feedback(
    session: AsyncSession, run_id: int, valor: str, comentario: str | None
) -> None:
    """One opinion per run: voting again replaces the previous vote and comment."""
    statement = insert(AgentFeedback).values(run_id=run_id, valor=valor, comentario=comentario)
    statement = statement.on_conflict_do_update(
        index_elements=[AgentFeedback.run_id],
        set_={"valor": valor, "comentario": comentario, "created_at": func.now()},
    )
    await session.execute(statement)


@dataclass(frozen=True, slots=True)
class DayCount:
    fecha: date
    consultas: int
    errores: int


@dataclass(frozen=True, slots=True)
class NegativeFeedback:
    run_id: int
    fecha: datetime
    pregunta: str
    respuesta: str | None
    comentario: str | None


@dataclass(frozen=True, slots=True)
class FeatureUsage:
    feature: str
    llamadas: int
    errores: int
    tokens_entrada: int
    tokens_salida: int
    latencia_media_ms: float | None


@dataclass(frozen=True, slots=True)
class BriefTotals:
    generados: int
    fallbacks: int


async def runs_per_day(session: AsyncSession, since: datetime, tz: str) -> list[DayCount]:
    day = cast(func.timezone(tz, AgentRun.created_at), Date)
    statement = (
        select(
            day.label("fecha"),
            func.count(),
            func.count().filter(AgentRun.estado == "error"),
        )
        .where(AgentRun.created_at >= since)
        .group_by(day)
        .order_by(day)
    )
    return [DayCount(d, int(n), int(e)) for d, n, e in await session.execute(statement)]


async def feedback_counts(session: AsyncSession, since: datetime) -> dict[str, int]:
    statement = (
        select(AgentFeedback.valor, func.count())
        .join(AgentRun, AgentRun.id == AgentFeedback.run_id)
        .where(AgentRun.created_at >= since)
        .group_by(AgentFeedback.valor)
    )
    return {valor: int(n) for valor, n in await session.execute(statement)}


async def negative_feedback(
    session: AsyncSession, since: datetime, limit: int
) -> list[NegativeFeedback]:
    statement = (
        select(
            AgentRun.id,
            AgentFeedback.created_at,
            AgentRun.pregunta,
            AgentRun.respuesta,
            AgentFeedback.comentario,
        )
        .join(AgentRun, AgentRun.id == AgentFeedback.run_id)
        .where(AgentFeedback.valor == "negativo", AgentRun.created_at >= since)
        .order_by(AgentFeedback.created_at.desc())
        .limit(limit)
    )
    return [NegativeFeedback(*row) for row in await session.execute(statement)]


async def usage_by_feature(session: AsyncSession, since: datetime) -> list[FeatureUsage]:
    statement = (
        select(
            LLMCall.feature,
            func.count(),
            func.count().filter(LLMCall.ok.is_(False)),
            func.coalesce(func.sum(LLMCall.input_tokens), 0),
            func.coalesce(func.sum(LLMCall.output_tokens), 0),
            func.avg(LLMCall.latency_ms),
        )
        .where(LLMCall.created_at >= since)
        .group_by(LLMCall.feature)
        .order_by(LLMCall.feature)
    )
    return [
        FeatureUsage(
            feature, int(n), int(errors), int(tin), int(tout), None if lat is None else float(lat)
        )
        for feature, n, errors, tin, tout, lat in await session.execute(statement)
    ]


async def brief_totals(session: AsyncSession, since: date) -> BriefTotals:
    """Briefs of the period: the last one per day (a forced regeneration replaces it)."""
    latest = (
        select(Brief.brief_date, Brief.fallback)
        .ext(distinct_on(Brief.brief_date))
        .where(Brief.brief_date >= since)
        .order_by(Brief.brief_date, Brief.created_at.desc(), Brief.id.desc())
        .subquery()
    )
    row = (
        await session.execute(
            select(func.count(), func.count().filter(latest.c.fallback.is_(True))).select_from(
                latest
            )
        )
    ).one()
    return BriefTotals(generados=int(row[0]), fallbacks=int(row[1]))
