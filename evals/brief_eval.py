"""Brief eval: generate the P1 brief over N past market days and measure how it got through.

Each snapshot is the market as the views would have shown it on that day
(`market.prices_as_of`), so the cases are real and different from each other. Briefs are not
stored and nothing is sent to Telegram.
"""

import asyncio
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import LLMProvider
from app.llm.errors import LLMError
from app.llm.telemetry import InMemoryCallLogger
from app.repositories import market as market_repo
from app.services.daily_brief import PROMPT_VERSION, generate_brief
from app.services.market_snapshot import build_snapshot
from evals.common import CaseCache, RunKey, SuiteReport, call_with_quota_wait, ratio

SNAPSHOTS = 10
LOOKBACK_DAYS = 180


async def snapshot_dates(
    sessions: async_sessionmaker[AsyncSession], count: int = SNAPSHOTS
) -> list[date]:
    """`count` trading days spread evenly over the last LOOKBACK_DAYS, newest first."""
    async with sessions() as session:
        days = list(
            (
                await session.execute(
                    text(
                        "SELECT DISTINCT fecha FROM precios "
                        "WHERE fecha > (SELECT max(fecha) FROM precios) - CAST(:days AS integer) "
                        "ORDER BY fecha DESC"
                    ),
                    {"days": LOOKBACK_DAYS},
                )
            ).scalars()
        )
    if len(days) <= count:
        return days
    step = (len(days) - 1) / (count - 1)
    return [days[round(i * step)] for i in range(count)]


LABELS = {
    "sin_reintento": "% de informes que pasan la verificación de números sin reintento",
    "fallback": "% de informes que terminan en la plantilla fija (fallback)",
}


async def run_suite(
    *,
    llm: LLMProvider,
    calls: InMemoryCallLogger,
    sessions: async_sessionmaker[AsyncSession],
    pause: float,
    fresh: bool,
    count: int = SNAPSHOTS,
) -> SuiteReport:
    cache = CaseCache(RunKey("brief", llm.name, llm.chat_model, PROMPT_VERSION), fresh)
    outcomes: dict[str, dict[str, Any]] = {}
    days = await snapshot_dates(sessions, count)
    for index, day in enumerate(days, 1):
        async with sessions() as session:
            rows = await market_repo.prices_as_of(session, day)
        snapshot = build_snapshot(rows, day)
        definition = snapshot.model_dump(mode="json")
        case_id = day.isoformat()
        cached = cache.get(case_id, definition)
        if cached is not None:
            outcomes[case_id] = cached
            continue
        print(f"[brief {index}/{len(days)}] {case_id}", flush=True)
        before = len(calls.records)
        try:
            result = await call_with_quota_wait(
                lambda snapshot=snapshot: generate_brief(snapshot, llm)
            )
            outcome: dict[str, Any] = {
                "fallback": result.fallback,
                "fallback_reason": result.fallback_reason,
                "llm_attempts": result.llm_attempts,
                "texto": result.texto,
            }
        except LLMError as exc:
            outcome = {"error": type(exc).__name__}
        outcome["llm_calls"] = len(calls.records) - before
        outcomes[case_id] = outcome
        # A fallback caused by the quota is not a property of the model: do not keep it.
        quota_fallback = "cuota" in str(outcome.get("fallback_reason") or "")
        if "error" not in outcome and not quota_fallback:
            cache.put(case_id, definition, outcome)
        await asyncio.sleep(pause)

    ok = [o for o in outcomes.values() if "error" not in o]
    first_try = [o for o in ok if not o["fallback"] and o["llm_attempts"] == 1]
    fallback = [o for o in ok if o["fallback"]]
    failures = [
        f"{day}: "
        + (
            f"error {o['error']}"
            if "error" in o
            else f"fallback ({o['fallback_reason']})"
            if o["fallback"]
            else f"pasó en el intento {o['llm_attempts']}"
        )
        for day, o in outcomes.items()
        if "error" in o or o["fallback"] or o["llm_attempts"] > 1
    ]
    return SuiteReport(
        suite="brief",
        provider=llm.name,
        model=llm.chat_model,
        prompt_version=PROMPT_VERSION,
        casos=len(outcomes),
        metrics={
            "sin_reintento": ratio(len(first_try), len(outcomes)),
            "fallback": ratio(len(fallback) + len(outcomes) - len(ok), len(outcomes)),
        },
        labels=LABELS,
        failures=failures,
        notes=[f"Días del snapshot: {', '.join(outcomes)}"],
        llm_calls=sum(int(o.get("llm_calls", 0)) for o in outcomes.values()),
    )
