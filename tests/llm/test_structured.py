"""generate_structured: schema sent to each provider, validation of the answer, fake scripting."""

from typing import Any, Literal

import anthropic
import pytest
from anthropic.types import Message as AnthropicMessage
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.llm import retry
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMProvider, UserMessage
from app.llm.errors import LLMResponseError
from app.llm.fake import FakeProvider, FakeScriptExhaustedError
from app.llm.gemini import GeminiProvider
from app.llm.structured import parse_structured


class ConfirmationDraft(BaseModel):
    """Minimal stand-in for the P3 extraction schema (fictional data only)."""

    grain: Literal["soja", "maiz", "trigo"]
    tons: float = Field(gt=0)
    currency: Literal["ARS", "USD"]


VALID_JSON = '{"grain": "soja", "tons": 30, "currency": "USD"}'
MESSAGES = [UserMessage("Confirmación ficticia: 30 t de soja en USD.")]


@pytest.fixture(autouse=True)
def _instant_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_delay(attempt: int) -> float:
        return 0.0

    monkeypatch.setattr(retry, "backoff_delay", no_delay)


def _gemini_response(text: str) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))
        ]
    )


def _anthropic_message(text: str) -> AnthropicMessage:
    return AnthropicMessage.model_validate(
        {
            "id": "msg_s",
            "type": "message",
            "role": "assistant",
            "model": "claude-test",
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
    )


# --- parse_structured ----------------------------------------------------------


def test_parse_structured_returns_a_validated_instance() -> None:
    """Protects the happy path; rejects returning raw dicts or skipping Pydantic coercion."""
    draft = parse_structured(VALID_JSON, ConfirmationDraft)

    assert draft == ConfirmationDraft(grain="soja", tons=30.0, currency="USD")


def test_parse_structured_rejects_values_outside_the_schema() -> None:
    """Protects P3 data quality; rejects accepting tons <= 0 or an unknown currency."""
    with pytest.raises(LLMResponseError, match=r"2 error\(s\).*currency.*tons"):
        parse_structured('{"grain": "soja", "tons": 0, "currency": "EUR"}', ConfirmationDraft)


def test_parse_structured_error_does_not_echo_document_content() -> None:
    """Protects against leaking documents to logs; rejects errors that quote the model output."""
    secret_text = '{"grain": "soja", "tons": -1, "currency": "Contraparte Ficticia SA"}'

    with pytest.raises(LLMResponseError) as excinfo:
        parse_structured(secret_text, ConfirmationDraft)

    assert "Contraparte Ficticia SA" not in str(excinfo.value)


@pytest.mark.parametrize("text", ["", "   ", "not json", '{"grain": "soja"'])
def test_parse_structured_rejects_empty_or_malformed_json(text: str) -> None:
    """Protects against silent repair; rejects empty, non-JSON or truncated output."""
    with pytest.raises(LLMResponseError):
        parse_structured(text, ConfirmationDraft)


# --- Gemini --------------------------------------------------------------------


async def test_gemini_requests_json_constrained_to_the_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protects Gemini structured mode; rejects a request without JSON mime type or schema."""
    client = genai.Client(api_key="fake")
    sent: list[types.GenerateContentConfig] = []

    async def generate_content(**kwargs: Any) -> types.GenerateContentResponse:
        sent.append(kwargs["config"])
        return _gemini_response(VALID_JSON)

    monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
    provider = GeminiProvider(api_key="fake", chat_model="g", embed_model="e", client=client)

    draft = await provider.generate_structured(MESSAGES, "Extraé los campos.", ConfirmationDraft)

    assert draft.tons == 30.0
    [config] = sent
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == ConfirmationDraft.model_json_schema()
    assert config.model_dump(include={"system_instruction"}) == {
        "system_instruction": "Extraé los campos."
    }


async def test_gemini_invalid_structured_output_raises_without_retrying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protects quota and correctness; rejects retrying or accepting schema-invalid output."""
    client = genai.Client(api_key="fake")
    calls = 0

    async def generate_content(**_: Any) -> types.GenerateContentResponse:
        nonlocal calls
        calls += 1
        return _gemini_response('{"grain": "girasol", "tons": 30, "currency": "USD"}')

    monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
    provider = GeminiProvider(api_key="fake", chat_model="g", embed_model="e", client=client)

    with pytest.raises(LLMResponseError):
        await provider.generate_structured(MESSAGES, None, ConfirmationDraft)
    assert calls == 1


async def test_plain_generate_does_not_request_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Protects free-text calls; rejects leaking JSON mode into generate()."""
    client = genai.Client(api_key="fake")
    sent: list[types.GenerateContentConfig] = []

    async def generate_content(**kwargs: Any) -> types.GenerateContentResponse:
        sent.append(kwargs["config"])
        return _gemini_response("hola")

    monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
    provider = GeminiProvider(api_key="fake", chat_model="g", embed_model="e", client=client)

    await provider.generate(MESSAGES)

    assert sent[0].response_mime_type is None
    assert sent[0].response_json_schema is None


# --- Anthropic -----------------------------------------------------------------


async def test_anthropic_sends_json_schema_output_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Protects Anthropic structured mode; rejects a request without a strict json_schema format."""
    client = anthropic.AsyncAnthropic(api_key="fake", max_retries=0)
    sent: list[dict[str, Any]] = []

    async def create(**kwargs: Any) -> AnthropicMessage:
        sent.append(kwargs)
        return _anthropic_message(VALID_JSON)

    monkeypatch.setattr(client.messages, "create", create)
    provider = AnthropicProvider(
        api_key="fake", model="claude-test", embedder=FakeProvider(), client=client
    )

    draft = await provider.generate_structured(MESSAGES, "sys", ConfirmationDraft)

    assert draft == ConfirmationDraft(grain="soja", tons=30.0, currency="USD")
    fmt = sent[0]["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["additionalProperties"] is False
    assert set(fmt["schema"]["required"]) == {"grain", "tons", "currency"}


async def test_anthropic_revalidates_constraints_the_api_cannot_enforce(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protects numeric bounds (moved to descriptions for the API); rejects tons=0 slipping in."""
    client = anthropic.AsyncAnthropic(api_key="fake", max_retries=0)

    async def create(**_: Any) -> AnthropicMessage:
        return _anthropic_message('{"grain": "soja", "tons": 0, "currency": "USD"}')

    monkeypatch.setattr(client.messages, "create", create)
    provider = AnthropicProvider(
        api_key="fake", model="claude-test", embedder=FakeProvider(), client=client
    )

    with pytest.raises(LLMResponseError, match="tons"):
        await provider.generate_structured(MESSAGES, None, ConfirmationDraft)


# --- Fake ----------------------------------------------------------------------


async def test_fake_returns_scripted_objects_dicts_and_json_in_order() -> None:
    """Protects scripting for P3 tests; rejects reordering or skipping scripted outputs."""
    fake = FakeProvider(
        structured_responses=[
            ConfirmationDraft(grain="trigo", tons=10, currency="ARS"),
            {"grain": "maiz", "tons": 20, "currency": "USD"},
            VALID_JSON,
        ]
    )

    results = [await fake.generate_structured(MESSAGES, None, ConfirmationDraft) for _ in range(3)]

    assert [r.grain for r in results] == ["trigo", "maiz", "soja"]
    assert fake.calls[-1].schema is ConfirmationDraft


async def test_fake_validates_scripted_dicts_like_a_real_provider() -> None:
    """Protects the invalid-output path in tests; rejects a fake accepting schema-invalid data."""
    fake = FakeProvider(structured_responses=[{"grain": "soja", "tons": -5, "currency": "USD"}])

    with pytest.raises(LLMResponseError):
        await fake.generate_structured(MESSAGES, None, ConfirmationDraft)


async def test_fake_without_script_fails_loudly() -> None:
    """Protects test honesty; rejects inventing a default object when nothing was scripted."""
    with pytest.raises(FakeScriptExhaustedError, match="ConfirmationDraft"):
        await FakeProvider().generate_structured(MESSAGES, None, ConfirmationDraft)


def test_all_providers_satisfy_the_protocol() -> None:
    """Protects interface parity; rejects a provider lacking generate_structured or embed."""
    providers: list[object] = [
        FakeProvider(),
        GeminiProvider(api_key="fake", chat_model="g", embed_model="e"),
        AnthropicProvider(api_key="fake", model="c", embedder=FakeProvider()),
    ]

    assert all(isinstance(p, LLMProvider) for p in providers)
