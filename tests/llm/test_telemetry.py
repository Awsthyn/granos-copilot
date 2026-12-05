"""Every LLM call is reported once with provider, model, tokens and latency."""

from collections.abc import AsyncIterator
from typing import Any

import anthropic
import pytest
from anthropic.types import Message as AnthropicMessage
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.llm import retry
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import EmbedTask, UserMessage
from app.llm.errors import QuotaExceededError
from app.llm.fake import FakeProvider
from app.llm.gemini import GeminiProvider
from app.llm.telemetry import (
    CallRecorder,
    InMemoryCallLogger,
    LLMCallRecord,
    LLMOperation,
    TokenUsage,
)

MESSAGES = [UserMessage("¿Cómo cerró la soja? (dato ficticio)")]


@pytest.fixture(autouse=True)
def _instant_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_delay(attempt: int) -> float:
        return 0.0

    monkeypatch.setattr(retry, "backoff_delay", no_delay)


def _gemini_response(
    text: str, *, prompt: int = 12, candidates: int = 7, thoughts: int | None = 3
) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))
        ],
        model_version="gemini-test-001",
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt,
            candidates_token_count=candidates,
            thoughts_token_count=thoughts,
        ),
    )


def _gemini(client: genai.Client, logger: InMemoryCallLogger) -> GeminiProvider:
    return GeminiProvider(
        api_key="fake",
        chat_model="gemini-test",
        embed_model="emb-test",
        client=client,
        call_logger=logger,
    )


# --- CallRecorder --------------------------------------------------------------


async def test_recorder_measures_latency_in_milliseconds() -> None:
    """Protects latency units; rejects seconds or negative values in latency_ms."""
    ticks = iter([10.0, 10.25])
    logger = InMemoryCallLogger()
    recorder = CallRecorder(logger, "gemini", clock=lambda: next(ticks))

    async def call() -> tuple[str, TokenUsage, str]:
        return "ok", TokenUsage(5, 2), "m"

    await recorder.run(LLMOperation.GENERATE, "m", call)

    assert logger.records == [
        LLMCallRecord("gemini", "m", LLMOperation.GENERATE, 5, 2, latency_ms=250)
    ]


async def test_failing_logger_never_breaks_the_llm_call() -> None:
    """Protects user requests from telemetry outages; rejects propagating a logger exception."""

    class BrokenLogger:
        async def record(self, call: LLMCallRecord) -> None:
            raise ConnectionError("db down")

    fake = FakeProvider(responses=["respuesta"], call_logger=BrokenLogger())

    assert await fake.generate(MESSAGES) == "respuesta"


# --- Gemini --------------------------------------------------------------------


async def test_gemini_generate_records_tokens_model_and_latency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protects the llm_calls contract; rejects missing tokens, wrong model or unbilled thinking."""
    client = genai.Client(api_key="fake")

    async def generate_content(**_: Any) -> types.GenerateContentResponse:
        return _gemini_response("ok")

    monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
    logger = InMemoryCallLogger()

    await _gemini(client, logger).generate(MESSAGES)

    [record] = logger.records
    assert (record.provider, record.model, record.operation) == (
        "gemini",
        "gemini-test-001",
        LLMOperation.GENERATE,
    )
    assert (record.input_tokens, record.output_tokens) == (12, 10)  # 7 visible + 3 thinking
    assert record.latency_ms >= 0
    assert record.error is None


async def test_retried_call_is_recorded_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Protects call counts; rejects one record per retry attempt (would inflate usage)."""
    client = genai.Client(api_key="fake")
    attempts = 0

    async def generate_content(**_: Any) -> types.GenerateContentResponse:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise genai_errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE"}})
        return _gemini_response("ok")

    monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
    logger = InMemoryCallLogger()

    await _gemini(client, logger).generate(MESSAGES)

    assert attempts == 3
    assert len(logger.records) == 1
    assert logger.records[0].error is None


async def test_quota_error_is_recorded_and_reraised(monkeypatch: pytest.MonkeyPatch) -> None:
    """Protects quota monitoring; rejects unrecorded failures or swallowing QuotaExceededError."""
    client = genai.Client(api_key="fake")

    async def generate_content(**_: Any) -> types.GenerateContentResponse:
        raise genai_errors.ClientError(
            429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota"}}
        )

    monkeypatch.setattr(client.aio.models, "generate_content", generate_content)
    logger = InMemoryCallLogger()

    with pytest.raises(QuotaExceededError):
        await _gemini(client, logger).generate(MESSAGES)

    [record] = logger.records
    assert record.error == "QuotaExceededError"
    assert (record.model, record.input_tokens, record.output_tokens) == ("gemini-test", None, None)


async def test_gemini_stream_records_once_with_final_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Protects stream telemetry; rejects one record per chunk or losing the final usage."""
    client = genai.Client(api_key="fake")

    async def chunks() -> AsyncIterator[types.GenerateContentResponse]:
        yield types.GenerateContentResponse(
            candidates=[
                types.Candidate(content=types.Content(role="model", parts=[types.Part(text="La ")]))
            ]
        )
        yield _gemini_response("soja", prompt=20, candidates=4, thoughts=None)

    async def generate_content_stream(**_: Any) -> AsyncIterator[types.GenerateContentResponse]:
        return chunks()

    monkeypatch.setattr(client.aio.models, "generate_content_stream", generate_content_stream)
    logger = InMemoryCallLogger()

    text = "".join([f async for f in _gemini(client, logger).stream(MESSAGES)])

    assert text == "La soja"
    [record] = logger.records
    assert (record.operation, record.input_tokens, record.output_tokens) == (
        LLMOperation.STREAM,
        20,
        4,
    )


async def test_gemini_embed_records_one_call_without_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protects embedding telemetry; rejects inventing token counts the API does not return."""
    client = genai.Client(api_key="fake")

    async def embed_content(**kwargs: Any) -> types.EmbedContentResponse:
        return types.EmbedContentResponse(
            embeddings=[types.ContentEmbedding(values=[1.0] * 768) for _ in kwargs["contents"]]
        )

    monkeypatch.setattr(client.aio.models, "embed_content", embed_content)
    logger = InMemoryCallLogger()

    await _gemini(client, logger).embed(["a", "b"], EmbedTask.DOCUMENT)

    [record] = logger.records
    assert (record.provider, record.model, record.operation) == (
        "gemini",
        "emb-test",
        LLMOperation.EMBED,
    )
    assert (record.input_tokens, record.output_tokens) == (None, None)


# --- Anthropic -----------------------------------------------------------------


async def test_anthropic_records_cached_input_tokens_as_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protects token accounting; rejects dropping cache read/write tokens from input_tokens."""
    client = anthropic.AsyncAnthropic(api_key="fake", max_retries=0)

    async def create(**_: Any) -> AnthropicMessage:
        return AnthropicMessage.model_validate(
            {
                "id": "msg_t",
                "type": "message",
                "role": "assistant",
                "model": "claude-test-20261201",
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 10,
                    "cache_creation_input_tokens": 100,
                    "cache_read_input_tokens": 1000,
                    "output_tokens": 5,
                },
            }
        )

    monkeypatch.setattr(client.messages, "create", create)
    logger = InMemoryCallLogger()
    provider = AnthropicProvider(
        api_key="fake",
        model="claude-test",
        embedder=FakeProvider(),
        client=client,
        call_logger=logger,
    )

    await provider.generate(MESSAGES)

    [record] = logger.records
    assert (record.provider, record.model) == ("anthropic", "claude-test-20261201")
    assert (record.input_tokens, record.output_tokens) == (1110, 5)


async def test_anthropic_embeddings_are_recorded_as_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    """Protects attribution; rejects logging Gemini embedding calls under the Anthropic provider."""
    gemini_client = genai.Client(api_key="fake")

    async def embed_content(**kwargs: Any) -> types.EmbedContentResponse:
        return types.EmbedContentResponse(
            embeddings=[types.ContentEmbedding(values=[0.5] * 768) for _ in kwargs["contents"]]
        )

    monkeypatch.setattr(gemini_client.aio.models, "embed_content", embed_content)
    logger = InMemoryCallLogger()
    provider = AnthropicProvider(
        api_key="fake",
        model="claude-test",
        embedder=_gemini(gemini_client, logger),
        call_logger=logger,
    )

    await provider.embed(["merma"], EmbedTask.QUERY)

    [record] = logger.records
    assert (record.provider, record.operation) == ("gemini", LLMOperation.EMBED)
