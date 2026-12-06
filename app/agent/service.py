"""One question to the agent, end to end: cache, run log, the loop, SSE-ready events.

Events: `step`* (tool and arguments), `token`* (the checked answer), `sources`, `done`
(run_id, estado, cached); or `error` (quota, llm_error). Tokens are sent after the answer is
checked, so a number that gets removed is never shown.
"""

import hashlib
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.loop import AgentResult, StepEvent, run_agent, tokens
from app.agent.prompts import PROMPT_VERSION
from app.agent.tools.base import ToolContext
from app.llm.base import LLMProvider
from app.llm.errors import LLMError, QuotaExceededError
from app.repositories import agent_runs as repo

CACHE_TTL_SECONDS = 600

QUOTA_MESSAGE = "Se agotó la cuota del proveedor de IA. Probá de nuevo en unos minutos."
LLM_ERROR_MESSAGE = "El proveedor de IA falló al responder. Probá de nuevo."


@dataclass(frozen=True, slots=True)
class AgentEvent:
    event: str
    data: dict[str, Any]


def normalize_question(pregunta: str) -> str:
    return " ".join(pregunta.casefold().split())


def cache_key(pregunta: str, provider: str, model: str) -> str:
    """Same question, prompt and model -> same key. There are no users yet: when the API
    gets authentication, the user must become part of this key (positions are per user)."""
    raw = f"{PROMPT_VERSION}|{provider}|{model}|{normalize_question(pregunta)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class DbStepLog:
    """Writes each step in its own short transaction, so a failed run keeps its trace."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], run_id: int) -> None:
        self._sessions = sessions
        self._run_id = run_id

    async def step(
        self,
        *,
        paso: int,
        tool: str,
        argumentos: dict[str, Any],
        resumen: str,
        ok: bool,
        latency_ms: int,
    ) -> None:
        async with self._sessions.begin() as session:
            await repo.add_step(
                session,
                run_id=self._run_id,
                paso=paso,
                tool=tool,
                argumentos=argumentos,
                resumen=resumen,
                ok=ok,
                latency_ms=latency_ms,
            )


def _answer_events(texto: str, fuentes: list[str]) -> list[AgentEvent]:
    events = [AgentEvent("token", {"texto": t}) for t in tokens(texto)]
    events.append(AgentEvent("sources", {"fuentes": fuentes}))
    return events


async def ask_agent(
    pregunta: str,
    *,
    sessions: async_sessionmaker[AsyncSession],
    llm: LLMProvider,
    ctx: ToolContext,
) -> AsyncIterator[AgentEvent]:
    key = cache_key(pregunta, llm.name, llm.chat_model)
    async with sessions() as session:
        cached = await repo.cached_answer(session, key, CACHE_TTL_SECONDS)
    if cached is not None:
        for event in _answer_events(cached.respuesta, cached.fuentes):
            yield event
        yield AgentEvent("done", {"run_id": cached.run_id, "cached": True})
        return

    async with sessions.begin() as session:
        run_id = await repo.create_run(
            session,
            pregunta=pregunta,
            cache_key=key,
            prompt_version=PROMPT_VERSION,
            provider=llm.name,
            model=llm.chat_model,
        )
    started = time.perf_counter()
    result: AgentResult | None = None
    pasos = 0

    async def fail(error_type: str) -> None:
        async with sessions.begin() as session:
            await repo.finish_run(
                session,
                run_id,
                estado="error",
                pasos=pasos,
                respuesta=None,
                fuentes=[],
                cifras_quitadas=[],
                reintentos=0,
                latency_ms=round((time.perf_counter() - started) * 1000),
                error_type=error_type,
            )

    try:
        async for item in run_agent(pregunta, llm=llm, ctx=ctx, log=DbStepLog(sessions, run_id)):
            if isinstance(item, StepEvent):
                pasos = item.paso
                yield AgentEvent(
                    "step",
                    {
                        "paso": item.paso,
                        "tool": item.tool,
                        "argumentos": item.argumentos,
                        "etiqueta": item.etiqueta,
                    },
                )
            else:
                result = item
    except QuotaExceededError:
        await fail("QuotaExceededError")
        yield AgentEvent("error", {"code": "quota", "message": QUOTA_MESSAGE, "run_id": run_id})
        return
    except LLMError as exc:
        await fail(type(exc).__name__)
        yield AgentEvent(
            "error", {"code": "llm_error", "message": LLM_ERROR_MESSAGE, "run_id": run_id}
        )
        return
    assert result is not None  # run_agent always ends with an AgentResult

    async with sessions.begin() as session:
        await repo.finish_run(
            session,
            run_id,
            estado=result.estado,
            pasos=result.pasos,
            respuesta=result.texto,
            fuentes=result.fuentes,
            cifras_quitadas=result.cifras_quitadas,
            reintentos=result.reintentos,
            latency_ms=round((time.perf_counter() - started) * 1000),
            borradores_descartados=result.borradores_descartados,
        )
    for event in _answer_events(result.texto, result.fuentes):
        yield event
    yield AgentEvent("done", {"run_id": run_id, "cached": False, "estado": result.estado})
