"""Deterministic in-memory provider for tests. Never touches the network."""

import hashlib
import json
import math
import struct
from collections import deque
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.llm.base import (
    EMBEDDING_DIMENSIONS,
    EmbedTask,
    LLMResponse,
    Message,
    ToolSpec,
    UserMessage,
)
from app.llm.structured import parse_structured
from app.llm.telemetry import (
    CallRecorder,
    LLMCallLogger,
    LLMOperation,
    NullCallLogger,
    TokenUsage,
)

ScriptedStructured = BaseModel | Mapping[str, Any] | str


class FakeScriptExhaustedError(AssertionError):
    """A test asked the fake for more scripted structured outputs than it was given."""


@dataclass(frozen=True, slots=True)
class RecordedCall:
    """One call made to the fake, for assertions in tests."""

    method: str
    messages: tuple[Message, ...]
    system: str | None = None
    tools: tuple[ToolSpec, ...] = ()
    schema: type[BaseModel] | None = None


def hash_embedding(text: str, task: EmbedTask, dimensions: int) -> list[float]:
    """Unit-length vector derived from SHA-256 of `task:text`; stable across runs and machines."""
    values: list[float] = []
    counter = 0
    seed = f"{task.value}:{text}".encode()
    while len(values) < dimensions:
        digest = hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
        # 8 unsigned 32-bit ints per digest, mapped to [-1, 1].
        values.extend(x / 0xFFFFFFFF * 2 - 1 for x in struct.unpack(">8I", digest))
        counter += 1
    vector = values[:dimensions]
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


def _word_count(*texts: str) -> int:
    """Deterministic stand-in for token counts."""
    return sum(len(text.split()) for text in texts)


def _prompt_words(messages: Sequence[Message], system: str | None) -> int:
    return _word_count(system or "", *(m.content for m in messages if isinstance(m, UserMessage)))


class FakeProvider:
    """`LLMProvider` with scripted answers and hash-based embeddings.

    - `responses`: texts returned in order by `generate` and `stream`; once used up,
      a default answer that echoes the last user message is returned.
    - `tool_responses`: `LLMResponse`s returned in order by `generate_with_tools`
      (use them to script tool calls); once used up, a plain text response.
    - `structured_responses`: returned in order by `generate_structured`. Each one is
      a model instance, a dict or a raw JSON string, and goes through the same
      validation as real providers: a dict or string that does not match the schema
      raises `LLMResponseError`, which lets tests exercise the invalid-output path.
      There is no default: running out raises `FakeScriptExhaustedError`.

    Token counts are word counts, so telemetry assertions are deterministic.
    """

    def __init__(
        self,
        *,
        responses: Sequence[str] = (),
        tool_responses: Sequence[LLMResponse] = (),
        structured_responses: Sequence[ScriptedStructured] = (),
        dimensions: int = EMBEDDING_DIMENSIONS,
        call_logger: LLMCallLogger | None = None,
    ) -> None:
        self._responses = deque(responses)
        self._tool_responses = deque(tool_responses)
        self._structured_responses = deque(structured_responses)
        self._dimensions = dimensions
        self._recorder = CallRecorder(call_logger or NullCallLogger(), self.name)
        self.calls: list[RecordedCall] = []

    @property
    def name(self) -> str:
        return "fake"

    @property
    def chat_model(self) -> str:
        return "fake-chat"

    @property
    def embed_model(self) -> str:
        return "fake-embed"

    def _next_text(self, messages: Sequence[Message]) -> str:
        if self._responses:
            return self._responses.popleft()
        last_user = next((m.content for m in reversed(messages) if isinstance(m, UserMessage)), "")
        return f"Fake answer to: {last_user}"

    async def generate(self, messages: Sequence[Message], system: str | None = None) -> str:
        self.calls.append(RecordedCall("generate", tuple(messages), system))

        async def call() -> tuple[str, TokenUsage, str]:
            text = self._next_text(messages)
            usage = TokenUsage(_prompt_words(messages, system), _word_count(text))
            return text, usage, self.chat_model

        return await self._recorder.run(LLMOperation.GENERATE, self.chat_model, call)

    async def stream(
        self, messages: Sequence[Message], system: str | None = None
    ) -> AsyncIterator[str]:
        self.calls.append(RecordedCall("stream", tuple(messages), system))
        started = self._recorder.start()
        text = self._next_text(messages)
        words = text.split(" ")
        for index, word in enumerate(words):
            yield word if index == len(words) - 1 else f"{word} "
        await self._recorder.emit(
            operation=LLMOperation.STREAM,
            model=self.chat_model,
            started=started,
            usage=TokenUsage(_prompt_words(messages, system), _word_count(text)),
        )

    async def generate_with_tools(
        self,
        messages: Sequence[Message],
        system: str | None,
        tools: Sequence[ToolSpec],
    ) -> LLMResponse:
        self.calls.append(
            RecordedCall("generate_with_tools", tuple(messages), system, tuple(tools))
        )

        async def call() -> tuple[LLMResponse, TokenUsage, str]:
            if self._tool_responses:
                response = self._tool_responses.popleft()
            else:
                response = LLMResponse(text=self._next_text(messages), model=self.chat_model)
            usage = TokenUsage(_prompt_words(messages, system), _word_count(response.text))
            return response, usage, self.chat_model

        return await self._recorder.run(LLMOperation.GENERATE_WITH_TOOLS, self.chat_model, call)

    async def generate_structured[T: BaseModel](
        self,
        messages: Sequence[Message],
        system: str | None,
        schema: type[T],
    ) -> T:
        self.calls.append(
            RecordedCall("generate_structured", tuple(messages), system, schema=schema)
        )
        if not self._structured_responses:
            raise FakeScriptExhaustedError(
                f"FakeProvider has no scripted structured response left for {schema.__name__}"
            )
        scripted = self._structured_responses.popleft()
        match scripted:
            case BaseModel():
                text = scripted.model_dump_json()
            case str():
                text = scripted
            case _:
                text = json.dumps(dict(scripted))

        async def call() -> tuple[str, TokenUsage, str]:
            usage = TokenUsage(_prompt_words(messages, system), _word_count(text))
            return text, usage, self.chat_model

        raw = await self._recorder.run(LLMOperation.GENERATE_STRUCTURED, self.chat_model, call)
        return parse_structured(raw, schema)

    async def embed(self, texts: Sequence[str], task: EmbedTask) -> list[list[float]]:
        self.calls.append(RecordedCall("embed", ()))

        async def call() -> tuple[list[list[float]], TokenUsage, str]:
            vectors = [hash_embedding(text, task, self._dimensions) for text in texts]
            return vectors, TokenUsage(_word_count(*texts), None), self.embed_model

        return await self._recorder.run(LLMOperation.EMBED, self.embed_model, call)
