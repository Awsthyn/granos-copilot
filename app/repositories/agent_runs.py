"""Agent run log, response cache and per-client rate limit (all in Postgres)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AgentRateLimit, AgentRun, AgentStep

# Runs whose answer can be served again from the cache.
CACHEABLE_ESTADOS = ("ok", "max_pasos", "no_verificada")


async def create_run(
    session: AsyncSession,
    *,
    pregunta: str,
    cache_key: str,
    prompt_version: str,
    provider: str,
    model: str,
) -> int:
    run = AgentRun(
        pregunta=pregunta,
        cache_key=cache_key,
        prompt_version=prompt_version,
        provider=provider,
        model=model,
        estado="en_curso",
    )
    session.add(run)
    await session.flush()
    return run.id


async def add_step(
    session: AsyncSession,
    *,
    run_id: int,
    paso: int,
    tool: str,
    argumentos: dict[str, Any],
    resumen: str,
    ok: bool,
    latency_ms: int,
) -> None:
    session.add(
        AgentStep(
            run_id=run_id,
            paso=paso,
            tool=tool,
            argumentos=argumentos,
            resumen=resumen,
            ok=ok,
            latency_ms=latency_ms,
        )
    )
    await session.flush()


async def finish_run(
    session: AsyncSession,
    run_id: int,
    *,
    estado: str,
    pasos: int,
    respuesta: str | None,
    fuentes: Sequence[str],
    cifras_quitadas: Sequence[str],
    reintentos: int,
    latency_ms: int,
    borradores_descartados: Sequence[dict[str, Any]] = (),
    error_type: str | None = None,
) -> None:
    await session.execute(
        update(AgentRun)
        .where(AgentRun.id == run_id)
        .values(
            finished_at=func.now(),
            estado=estado,
            pasos=pasos,
            respuesta=respuesta,
            fuentes=list(fuentes),
            cifras_quitadas=list(cifras_quitadas),
            reintentos=reintentos,
            latency_ms=latency_ms,
            borradores_descartados=list(borradores_descartados),
            error_type=error_type,
        )
    )


@dataclass(frozen=True, slots=True)
class CachedAnswer:
    run_id: int
    respuesta: str
    fuentes: list[str]
    created_at: datetime


async def cached_answer(
    session: AsyncSession, cache_key: str, ttl_seconds: int
) -> CachedAnswer | None:
    """Newest finished answer to the same question within the TTL."""
    statement = (
        select(AgentRun.id, AgentRun.respuesta, AgentRun.fuentes, AgentRun.created_at)
        .where(
            AgentRun.cache_key == cache_key,
            AgentRun.estado.in_(CACHEABLE_ESTADOS),
            AgentRun.respuesta.is_not(None),
            AgentRun.created_at > func.now() - func.make_interval(0, 0, 0, 0, 0, 0, ttl_seconds),
        )
        .order_by(AgentRun.created_at.desc())
        .limit(1)
    )
    row = (await session.execute(statement)).first()
    if row is None or row.respuesta is None:
        return None
    return CachedAnswer(row.id, row.respuesta, list(row.fuentes), row.created_at)


async def hit_rate_limit(session: AsyncSession, client_key: str, window_seconds: int) -> int:
    """Count one request for `client_key` in the current fixed window; return the count.

    Atomic (INSERT ... ON CONFLICT DO UPDATE), so concurrent requests cannot both slip
    under the limit. Rows of windows already closed are deleted on the way.
    """
    window_start = text(
        "to_timestamp(floor(extract(epoch from now()) / :window) * :window)"
    ).bindparams(window=window_seconds)
    await session.execute(
        delete(AgentRateLimit).where(
            AgentRateLimit.window_start
            < func.now() - func.make_interval(0, 0, 0, 0, 0, 0, window_seconds)
        )
    )
    statement = (
        insert(AgentRateLimit)
        .values(client_key=client_key, window_start=window_start, hits=1)
        .on_conflict_do_update(
            constraint="pk_agent_rate_limits",
            set_={"hits": AgentRateLimit.hits + 1},
        )
        .returning(AgentRateLimit.hits)
    )
    hits = await session.scalar(statement)
    return int(hits or 0)
