from collections.abc import Sequence

from pydantic import BaseModel

from app.llm.base import Message, UserMessage
from app.llm.errors import QuotaExceededError
from app.llm.fake import FakeProvider
from app.services.brief_guardrail import check_brief_text
from app.services.daily_brief import DailyBrief, generate_brief, template_brief
from tests.services.factories import WEDNESDAY_AFTER, standard_snapshot

GOOD = DailyBrief(
    titulo="Soja firme y maíz en alza",
    bullets=[
        "La soja en Rosario quedó en $ 575.000/t, +0,88%.",
        "El maíz subió 1,89% a $ 288.000/t.",
        "El trigo cerró en $ 318.600/t, +1,73%.",
    ],
    cierre="Seguimos atentos al mercado.",
    cifras_usadas=["$ 575.000/t", "+0,88%", "1,89%", "$ 288.000/t", "$ 318.600/t", "+1,73%"],
)
BAD_NUMBER = GOOD.model_copy(update={"bullets": ["La soja tocó $ 600.000/t.", *GOOD.bullets[1:]]})


class QuotaProvider(FakeProvider):
    """Fake that fails every structured call with a quota error."""

    async def generate_structured[T: BaseModel](
        self, messages: Sequence[Message], system: str | None, schema: type[T]
    ) -> T:
        await super().generate_structured(messages, system, schema)
        raise QuotaExceededError("429")


def _structured_calls(fake: FakeProvider) -> int:
    return sum(1 for call in fake.calls if call.method == "generate_structured")


async def test_valid_brief_is_used_on_first_try() -> None:
    """Protects the happy path; rejects falling back or retrying when the brief is valid."""
    fake = FakeProvider(structured_responses=[GOOD])

    result = await generate_brief(standard_snapshot(), fake)

    assert (result.fallback, result.llm_attempts) == (False, 1)
    assert result.brief == GOOD
    assert "• La soja en Rosario quedó en $ 575.000/t, +0,88%." in result.texto
    assert result.texto.endswith("dato del 04/12/2026.")


async def test_invented_number_triggers_one_retry_with_the_error() -> None:
    """Protects the retry; rejects sending an invented figure or retrying without the reason."""
    fake = FakeProvider(structured_responses=[BAD_NUMBER, GOOD])

    result = await generate_brief(standard_snapshot(), fake)

    assert (result.fallback, result.llm_attempts) == (False, 2)
    retry = fake.calls[1].messages[-1]
    assert isinstance(retry, UserMessage)
    assert "cifra que no está en el snapshot: 600.000" in retry.content


async def test_second_failure_returns_template_fallback() -> None:
    """Protects the safety net; rejects an LLM text that failed twice, or a third LLM call."""
    fake = FakeProvider(structured_responses=[BAD_NUMBER, BAD_NUMBER])

    result = await generate_brief(standard_snapshot(), fake)

    assert result.fallback is True
    assert _structured_calls(fake) == 2
    assert "600.000" not in result.texto
    assert result.brief.titulo == "Mercado de granos: datos del 04/12/2026"
    assert "600.000" in (result.fallback_reason or "")


async def test_malformed_llm_output_is_retried() -> None:
    """Protects robustness; rejects failing outright on one invalid JSON answer."""
    fake = FakeProvider(structured_responses=['{"titulo": "x"}', GOOD])

    result = await generate_brief(standard_snapshot(), fake)

    assert (result.fallback, result.llm_attempts) == (False, 2)


async def test_quota_error_falls_back_without_retrying() -> None:
    """Protects the free-tier quota; rejects spending a second call after a 429."""
    fake = QuotaProvider(structured_responses=[GOOD, GOOD])

    result = await generate_brief(standard_snapshot(), fake)

    assert result.fallback is True
    assert _structured_calls(fake) == 1
    assert result.fallback_reason == "cuota del LLM agotada"


def test_template_fallback_passes_the_guardrail() -> None:
    """Protects the fallback itself; rejects a template that would quote figures not in the data."""
    snapshot = standard_snapshot()
    brief = template_brief(snapshot)

    result = check_brief_text(
        titulo=brief.titulo,
        bullets=brief.bullets,
        cierre=brief.cierre,
        cifras=brief.cifras_usadas,
        snapshot=snapshot,
    )

    assert result.ok, result.issues
    assert brief.bullets[0].startswith("Soja: pizarra Rosario $ 575.000/t (+0,88%)")


async def test_stale_data_is_stated_in_the_text_and_prompt() -> None:
    """Protects 'old data is never passed off as today's'; rejects a brief without the notice."""
    fake = FakeProvider(structured_responses=[GOOD])

    result = await generate_brief(standard_snapshot(WEDNESDAY_AFTER), fake)

    assert "el dato más reciente es del 04/12/2026, de hace 3 días hábiles" in result.texto
    prompt = fake.calls[0].messages[0]
    assert isinstance(prompt, UserMessage)
    assert "No digas 'hoy' ni 'ayer'" in prompt.content


async def test_fresh_data_has_no_stale_notice() -> None:
    """Protects against noise; rejects a stale warning for Friday's data on Monday."""
    result = await generate_brief(standard_snapshot(), FakeProvider(structured_responses=[GOOD]))

    assert "Ojo:" not in result.texto


async def test_illustrative_prices_are_stated_at_the_end() -> None:
    """Protects the fictional-data label; rejects a brief that hides illustrative prices."""
    fake = FakeProvider(structured_responses=[GOOD])

    result = await generate_brief(standard_snapshot(es_ilustrativo=True), fake)

    lines = result.texto.splitlines()
    assert "algunos precios de este informe son ilustrativos" in lines[-3]


async def test_telegram_text_is_escaped_markdown_v2() -> None:
    """Protects Telegram delivery; rejects reserved characters left unescaped in the message."""
    result = await generate_brief(standard_snapshot(), FakeProvider(structured_responses=[GOOD]))

    assert result.texto_telegram.startswith("*Soja firme y maíz en alza*")
    assert r"\+0,88%\." in result.texto_telegram
    assert "(+" not in result.texto_telegram
