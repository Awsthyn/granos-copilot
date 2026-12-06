"""The agent loop: the model picks tools, code runs them, the final answer is checked.

    up to MAX_STEPS rounds of generate_with_tools -> run the requested tools -> feed results
    if every round asked for tools: one last call asking for an answer with what it has
    check the answer (numbers backed by tool results, no advice); one corrective retry;
    then remove what is still unbacked, or replace advice with a fixed answer

The loop yields a `StepEvent` before each tool runs (for "consultando precios...") and an
`AgentResult` at the end. LLM errors (quota, provider failure) propagate to the caller.
"""

import json
import logging
import re
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal, Protocol

from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from app.agent.guardrail import (
    SAFE_ADVICE_ANSWER,
    check_answer,
    removal_note,
    remove_unbacked,
)
from app.agent.prompts import MAX_STEPS_PROMPT, correction_prompt, system_prompt
from app.agent.tools import TOOLS
from app.agent.tools.base import AnyTool, ToolContext, ToolError
from app.agent.tools.hedge import LEYENDA, SIMULATE_HEDGE, SimulateHedgeInput, scenario_inputs
from app.llm.base import (
    AssistantMessage,
    LLMProvider,
    Message,
    ToolCall,
    ToolResult,
    ToolResultMessage,
    UserMessage,
)
from app.services.number_check import trusted_from_json_text, trusted_from_text

logger = logging.getLogger(__name__)

MAX_STEPS = 6
SUMMARY_CHARS = 500
MAX_STEPS_NOTE = (
    "Nota: llegué al máximo de consultas permitidas para una pregunta, así que la respuesta "
    "puede estar incompleta."
)
EMPTY_ANSWER = "No pude armar una respuesta con las herramientas que tengo."

Estado = Literal["ok", "max_pasos", "no_verificada"]


class StepLog(Protocol):
    async def step(
        self,
        *,
        paso: int,
        tool: str,
        argumentos: dict[str, Any],
        resumen: str,
        ok: bool,
        latency_ms: int,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class StepEvent:
    paso: int
    tool: str
    argumentos: dict[str, Any]
    etiqueta: str


@dataclass(frozen=True, slots=True)
class AgentResult:
    texto: str
    fuentes: list[str]
    pasos: int
    estado: Estado
    cifras_quitadas: list[str]
    reintentos: int
    # Model drafts not shown as written, with why: kept for evals and prompt tuning.
    borradores_descartados: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


@dataclass(frozen=True, slots=True)
class _Checked:
    texto: str
    quitadas: list[str]
    reintentos: int
    advice_replaced: bool
    descartados: list[dict[str, Any]]


def _draft(etapa: str, texto: str, motivos: list[str]) -> dict[str, Any]:
    return {"etapa": etapa, "texto": texto, "motivos": motivos}


@dataclass
class _Evidence:
    """What tools returned in this run: the only source of numbers for the answer."""

    values: set[Decimal] = field(default_factory=set[Decimal])
    dates: set[date] = field(default_factory=set[date])
    fuentes: list[str] = field(default_factory=list[str])
    tools_used: set[str] = field(default_factory=set[str])
    # Validated inputs of every hedge scenario run, restated under the answer.
    hedges: list[SimulateHedgeInput] = field(default_factory=list[SimulateHedgeInput])

    def add_result(self, content: str) -> None:
        values, dates = trusted_from_json_text(content)
        self.values |= values
        self.dates |= dates

    def add_fuentes(self, fuentes: Sequence[str]) -> None:
        for fuente in fuentes:
            if fuente not in self.fuentes:
                self.fuentes.append(fuente)


def _error(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


def _validation_message(exc: ValidationError) -> str:
    details = "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'argumentos'}: {e['msg']}" for e in exc.errors()
    )
    return f"Argumentos inválidos ({details}). Corregilos y volvé a llamar."


async def _run_tool(
    call: ToolCall, ctx: ToolContext, tools: dict[str, AnyTool], evidence: _Evidence
) -> tuple[str, bool]:
    """Run one tool call; return (content for the model, ok). LLM errors propagate."""
    tool = tools.get(call.name)
    if tool is None:
        return _error(f"No existe la herramienta {call.name!r}."), False
    try:
        output = await tool.execute(ctx, call.arguments)
    except ValidationError as exc:
        return _error(_validation_message(exc)), False
    except ToolError as exc:
        return _error(str(exc)), False
    except DBAPIError:
        logger.exception("tool %s failed in the database", call.name)
        return _error("La consulta a la base falló o tardó demasiado. Probá más tarde."), False
    evidence.add_fuentes(output.fuentes)
    evidence.tools_used.add(call.name)
    if call.name == SIMULATE_HEDGE.name:
        evidence.hedges.append(SimulateHedgeInput.model_validate(call.arguments))
    return output.model_dump_json(), True


def _summary(content: str) -> str:
    """Result for the step log, without its sources (kept on the run) and truncated."""
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        payload.pop("fuentes", None)  # pyright: ignore[reportUnknownMemberType]
        content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return content if len(content) <= SUMMARY_CHARS else content[: SUMMARY_CHARS - 1] + "…"


async def run_agent(
    pregunta: str,
    *,
    llm: LLMProvider,
    ctx: ToolContext,
    log: StepLog,
    tools: Sequence[AnyTool] = TOOLS,
    max_steps: int = MAX_STEPS,
) -> AsyncIterator[StepEvent | AgentResult]:
    by_name = {tool.name: tool for tool in tools}
    specs = [tool.spec() for tool in tools]
    system = system_prompt(ctx.today)
    evidence = _Evidence()
    trusted_from_text(pregunta, evidence.values, evidence.dates)  # the user's own numbers
    evidence.dates.add(ctx.today)
    messages: list[Message] = [UserMessage(pregunta)]

    final: str | None = None
    pasos = 0
    for paso in range(1, max_steps + 1):
        response = await llm.generate_with_tools(messages, system, specs)
        if not response.tool_calls:
            final = response.text
            break
        pasos = paso
        messages.append(response.to_message())
        results: list[ToolResult] = []
        for call in response.tool_calls:
            tool = by_name.get(call.name)
            yield StepEvent(
                paso=paso,
                tool=call.name,
                argumentos=call.arguments,
                etiqueta=tool.etiqueta if tool else "consultando...",
            )
            started = time.perf_counter()
            content, ok = await _run_tool(call, ctx, by_name, evidence)
            evidence.add_result(content)
            await log.step(
                paso=paso,
                tool=call.name,
                argumentos=call.arguments,
                resumen=_summary(content),
                ok=ok,
                latency_ms=round((time.perf_counter() - started) * 1000),
            )
            results.append(ToolResult(call.id, call.name, content, is_error=not ok))
        messages.append(ToolResultMessage(tuple(results)))

    hit_max = final is None
    if final is None:
        messages.append(UserMessage(MAX_STEPS_PROMPT))
        response = await llm.generate_with_tools(messages, system, specs)
        final = response.text  # tool calls requested now are not run

    checked = await _checked_answer(
        final, llm=llm, messages=messages, system=system, specs=specs, evidence=evidence
    )
    texto, quitadas = checked.texto, checked.quitadas
    if hit_max:
        texto = f"{MAX_STEPS_NOTE}\n\n{texto}"
    if evidence.hedges and not checked.advice_replaced:
        # Inputs, then the legend, both added by code: the legend always closes the answer.
        inputs = "\n".join(dict.fromkeys(scenario_inputs(h) for h in evidence.hedges))
        texto = texto.replace(LEYENDA, "").rstrip()
        texto = f"{texto}\n\n{inputs}\n\n{LEYENDA}"
    estado: Estado = "max_pasos" if hit_max else "no_verificada" if quitadas else "ok"
    yield AgentResult(
        texto=texto,
        fuentes=evidence.fuentes,
        pasos=pasos,
        estado=estado,
        cifras_quitadas=quitadas,
        reintentos=checked.reintentos,
        borradores_descartados=checked.descartados,
    )


async def _checked_answer(
    candidate: str,
    *,
    llm: LLMProvider,
    messages: list[Message],
    system: str,
    specs: Sequence[Any],
    evidence: _Evidence,
) -> _Checked:
    candidate = candidate.strip() or EMPTY_ANSWER
    check = check_answer(candidate, evidence.values, evidence.dates)
    reintentos = 0
    descartados: list[dict[str, Any]] = []
    etapa = "primer intento"
    if not check.ok:
        reintentos = 1
        descartados.append(_draft(etapa, candidate, check.issues()))
        retry_messages = [
            *messages,
            AssistantMessage(content=candidate),
            UserMessage(correction_prompt(check.issues())),
        ]
        retry = await llm.generate_with_tools(retry_messages, system, specs)
        if retry.text.strip() and not retry.tool_calls:
            candidate, etapa = retry.text.strip(), "reintento"
            check = check_answer(candidate, evidence.values, evidence.dates)
        else:
            motivo = "el reintento pidió herramientas" if retry.tool_calls else "reintento vacío"
            descartados.append(_draft("reintento", retry.text, [motivo]))
    if check.advice:
        if etapa == "reintento":
            descartados.append(_draft(etapa, candidate, check.issues()))
        return _Checked(SAFE_ADVICE_ANSWER, [], reintentos, True, descartados)
    if check.unbacked:
        if etapa == "reintento":
            descartados.append(_draft(etapa, candidate, check.issues()))
        quitadas = [f.text for f in check.unbacked]
        texto = f"{remove_unbacked(candidate, check.unbacked)}\n\n{removal_note(len(quitadas))}"
        return _Checked(texto, quitadas, reintentos, False, descartados)
    return _Checked(candidate, [], reintentos, False, descartados)


def tokens(text: str) -> list[str]:
    """Split a checked answer into word-sized fragments for the SSE stream."""
    return re.findall(r"\S+\s*|\s+", text)
