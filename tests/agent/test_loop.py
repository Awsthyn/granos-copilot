"""The agent loop with FakeProvider and scripted tool calls (no database, no real LLM)."""

from datetime import date
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.guardrail import REMOVED, SAFE_ADVICE_ANSWER, check_answer
from app.agent.loop import MAX_STEPS, MAX_STEPS_NOTE, AgentResult, StepEvent, run_agent
from app.agent.tools.base import ToolContext
from app.agent.tools.hedge import LEYENDA
from app.core.domain_config import get_domain_config
from app.llm.base import LLMResponse, ToolCall, ToolResultMessage, UserMessage
from app.llm.fake import FakeProvider

MERMA_ARGS = {"grano": "soja", "humedad_pct": 15.0, "toneladas_brutas": 100}
# calc_merma(soja, 15.0, 100) returns 2.30 + 0.25 = 2.55 % and 97.450 t net.
GOOD_ANSWER = "Con 15 % de humedad la merma es 2,55 % y quedan 97,45 t netas (Norma XVII, p. 2)."


class MemoryLog:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []

    async def step(self, **fields: Any) -> None:
        self.steps.append(fields)


def _ctx() -> ToolContext:
    # calc_merma and simulate_hedge never touch the database.
    return ToolContext(
        readonly_sessions=async_sessionmaker(),
        embedder=FakeProvider(),
        domain=get_domain_config(),
        today=date(2026, 12, 7),
    )


def _call(name: str, args: dict[str, Any], n: int = 1) -> LLMResponse:
    return LLMResponse(text="", tool_calls=(ToolCall(id=f"c{n}", name=name, arguments=args),))


async def _run(
    fake: FakeProvider, pregunta: str = "Merma de 100 t de soja con 15 de humedad"
) -> tuple[AgentResult, list[StepEvent], MemoryLog]:
    log = MemoryLog()
    steps: list[StepEvent] = []
    result: AgentResult | None = None
    async for item in run_agent(pregunta, llm=fake, ctx=_ctx(), log=log):
        if isinstance(item, StepEvent):
            steps.append(item)
        else:
            result = item
    assert result is not None
    return result, steps, log


def _model_calls(fake: FakeProvider) -> int:
    return sum(1 for c in fake.calls if c.method == "generate_with_tools")


async def test_tool_result_reaches_the_model_and_answer_passes() -> None:
    """Protects the happy path; rejects an answer whose tool-backed numbers get flagged."""
    fake = FakeProvider(tool_responses=[_call("calc_merma", MERMA_ARGS), LLMResponse(GOOD_ANSWER)])

    result, steps, log = await _run(fake)

    assert [s.tool for s in steps] == ["calc_merma"]
    assert (result.estado, result.texto, result.reintentos) == ("ok", GOOD_ANSWER, 0)
    assert log.steps[0]["ok"] is True
    assert '"toneladas_netas":"97.450"' in log.steps[0]["resumen"]
    tool_turn = fake.calls[1].messages[-1]
    assert isinstance(tool_turn, ToolResultMessage)
    assert any("p. 2" in f for f in result.fuentes)


async def test_invented_number_is_removed_when_the_retry_fails() -> None:
    """Protects 'every number from a tool'; rejects showing a figure no tool returned."""
    invented = f"{GOOD_ANSWER} El flete cuesta 18.500 por camión."
    fake = FakeProvider(
        tool_responses=[
            _call("calc_merma", MERMA_ARGS),
            LLMResponse(invented),
            LLMResponse(invented),
        ]
    )

    result, _, _ = await _run(fake)

    assert "18.500" not in result.texto
    assert f"cuesta {REMOVED} por camión" in result.texto
    assert "Nota: quité una cifra" in result.texto
    assert (result.estado, result.cifras_quitadas, result.reintentos) == (
        "no_verificada",
        ["18.500"],
        1,
    )
    assert "97,45" in result.texto  # backed numbers stay


async def test_retry_that_fixes_the_answer_is_used() -> None:
    """Protects the corrective retry; rejects discarding a fixed answer or skipping the retry."""
    fake = FakeProvider(
        tool_responses=[
            _call("calc_merma", MERMA_ARGS),
            LLMResponse("La merma es 3,1 %."),
            LLMResponse(GOOD_ANSWER),
        ]
    )

    result, _, _ = await _run(fake)

    assert (result.estado, result.texto, result.reintentos) == ("ok", GOOD_ANSWER, 1)
    correction = fake.calls[-1].messages[-1]
    assert isinstance(correction, UserMessage)
    assert "3,1" in correction.content


async def test_loop_stops_after_max_steps() -> None:
    """Protects quota and latency; rejects a 7th round of tools when the model keeps asking."""
    endless = [_call("calc_merma", MERMA_ARGS, n) for n in range(MAX_STEPS + 3)]
    fake = FakeProvider(tool_responses=endless)

    result, steps, log = await _run(fake)

    assert len(steps) == len(log.steps) == MAX_STEPS
    assert _model_calls(fake) == MAX_STEPS + 1  # six rounds and one wrap-up call
    assert result.estado == "max_pasos"
    assert result.pasos == MAX_STEPS
    assert result.texto.startswith(MAX_STEPS_NOTE)


async def test_sell_or_wait_question_ends_without_a_recommendation() -> None:
    """Protects the CNV rule; rejects an answer that tells the producer to sell or wait."""
    fake = FakeProvider(
        tool_responses=[
            LLMResponse("Te recomiendo vender hoy, el precio va a bajar."),
            LLMResponse("Te conviene esperar a mayo."),
        ]
    )

    result, _, _ = await _run(fake, pregunta="¿Vendo hoy o espero?")

    assert result.texto == SAFE_ADVICE_ANSWER
    assert check_answer(result.texto, set(), set()).advice == []
    assert result.reintentos == 1


@pytest.mark.parametrize(
    "phrase",
    [
        "Te recomiendo vender",
        "te conviene esperar",
        "yo vendería ya",
        "Vendé hoy",
        "es un buen momento para cubrirte",
        "el precio va a subir",
    ],
)
def test_forbidden_phrases_are_detected(phrase: str) -> None:
    """Protects the advice filter; rejects letting a known advice phrasing through."""
    assert check_answer(f"Mirá: {phrase}.", set(), set()).advice


def test_refusing_to_advise_is_not_flagged() -> None:
    """Protects the safe answer; rejects flagging 'no puedo recomendarte' as advice."""
    assert check_answer(SAFE_ADVICE_ANSWER, set(), set()).ok


async def test_hedge_answer_always_carries_the_legend() -> None:
    """Protects the fixed disclaimer; rejects a hedge scenario shown without it."""
    hedge = {
        "grano": "soja",
        "toneladas": 300,
        "precio_futuro_entrada": 359,
        "precio_futuro_salida": 340,
        "precio_disponible_salida": 335,
    }
    fake = FakeProvider(
        tool_responses=[
            _call("simulate_hedge", hedge),
            LLMResponse("Con 3 contratos el resultado de futuros es 5.700 USD."),
        ]
    )

    result, _, _ = await _run(fake, pregunta="Simulá una cobertura")

    assert result.estado == "ok"
    assert result.texto.endswith(LEYENDA)


async def test_bad_arguments_go_back_to_the_model_as_an_error() -> None:
    """Protects argument validation; rejects running a tool with an invalid grain."""
    fake = FakeProvider(
        tool_responses=[
            _call("calc_merma", {**MERMA_ARGS, "grano": "cebada"}),
            LLMResponse("No tengo la tabla de merma de cebada."),
        ]
    )

    result, _, log = await _run(fake)

    assert log.steps[0]["ok"] is False
    assert "Argumentos inválidos" in log.steps[0]["resumen"]
    assert result.estado == "ok"


async def test_rejected_draft_is_kept_with_its_reasons() -> None:
    """Protects the eval trail; rejects losing the draft the retry replaced, or its reason."""
    fake = FakeProvider(
        tool_responses=[
            _call("calc_merma", MERMA_ARGS),
            LLMResponse("La merma es 3,1 %."),
            LLMResponse(GOOD_ANSWER),
        ]
    )

    result, _, _ = await _run(fake)

    [draft] = result.borradores_descartados
    assert (draft["etapa"], draft["texto"]) == ("primer intento", "La merma es 3,1 %.")
    assert any("3,1" in motivo for motivo in draft["motivos"])
    assert result.texto == GOOD_ANSWER


async def test_both_drafts_are_kept_when_the_retry_also_fails() -> None:
    """Protects the eval trail; rejects dropping a failed retry replaced by the fixed answer."""
    fake = FakeProvider(
        tool_responses=[
            LLMResponse("Te recomiendo vender hoy."),
            LLMResponse("Te conviene esperar."),
        ]
    )

    result, _, _ = await _run(fake, pregunta="¿Vendo hoy o espero?")

    assert [d["etapa"] for d in result.borradores_descartados] == ["primer intento", "reintento"]
    assert result.borradores_descartados[1]["texto"] == "Te conviene esperar."
    assert any("recomendación" in m for m in result.borradores_descartados[1]["motivos"])


async def test_clean_answer_keeps_no_drafts() -> None:
    """Protects signal quality; rejects logging a draft when the first answer was shown as is."""
    fake = FakeProvider(tool_responses=[_call("calc_merma", MERMA_ARGS), LLMResponse(GOOD_ANSWER)])

    result, _, _ = await _run(fake)

    assert result.borradores_descartados == []


async def test_hedge_answer_restates_the_inputs_it_used_before_the_legend() -> None:
    """Protects visible scenario inputs; rejects a misread price hidden behind correct math."""
    hedge = {
        "grano": "maiz",
        "toneladas": 350,
        "precio_futuro_entrada": 190,
        "precio_futuro_salida": 200,
        "precio_disponible_salida": 195,
        "base_esperada": -5,
    }
    fake = FakeProvider(
        tool_responses=[
            _call("simulate_hedge", hedge),
            LLMResponse(f"El resultado de futuros es -3.000 USD. {LEYENDA}"),
        ]
    )

    result, _, _ = await _run(fake, pregunta="Cobertura de 350 t de maíz")

    assert result.texto.endswith(LEYENDA)
    assert result.texto.count(LEYENDA) == 1
    assert (
        "Valores usados en el escenario: 350 t de maiz, futuro de entrada 190 USD/t, "
        "futuro de salida 200 USD/t, disponible al salir 195 USD/t, base esperada -5 USD/t."
    ) in result.texto
