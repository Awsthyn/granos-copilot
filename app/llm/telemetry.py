"""Per-call LLM telemetry: who answered, with which model, how many tokens, how long.

Providers report one `LLMCallRecord` per logical call (after retries) to an
`LLMCallLogger`. The database-backed logger that writes the `llm_calls` table
is `app.repositories.llm_calls.DbCallLogger`; without a database the app uses `NullCallLogger` and
tests use `InMemoryCallLogger`.
"""

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

logger = logging.getLogger(__name__)

Clock = Callable[[], float]


class LLMOperation(StrEnum):
    GENERATE = "generate"
    STREAM = "stream"
    GENERATE_WITH_TOOLS = "generate_with_tools"
    GENERATE_STRUCTURED = "generate_structured"
    EMBED = "embed"


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Token counts as reported by the provider. None when the provider does not report them."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class LLMCallRecord:
    """One row of the `llm_calls` table (plus the feature the logger adds)."""

    provider: str
    model: str
    operation: LLMOperation
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    # Exception class name when the call failed (e.g. "QuotaExceededError"), else None.
    error: str | None = None


class LLMCallLogger(Protocol):
    async def record(self, call: LLMCallRecord) -> None: ...


class NullCallLogger:
    """Discards records. Used when no database is configured."""

    async def record(self, call: LLMCallRecord) -> None:
        return None


class InMemoryCallLogger:
    """Keeps records in a list, for tests and the smoke script."""

    def __init__(self) -> None:
        self.records: list[LLMCallRecord] = []

    async def record(self, call: LLMCallRecord) -> None:
        self.records.append(call)


class CallRecorder:
    """Builds and emits records for one provider. A failing logger never breaks an LLM call."""

    def __init__(
        self, call_logger: LLMCallLogger, provider: str, clock: Clock = time.perf_counter
    ) -> None:
        self._logger = call_logger
        self._provider = provider
        self._clock = clock

    def start(self) -> float:
        return self._clock()

    async def emit(
        self,
        *,
        operation: LLMOperation,
        model: str,
        started: float,
        usage: TokenUsage | None = None,
        error: BaseException | None = None,
    ) -> None:
        usage = usage or TokenUsage()
        record = LLMCallRecord(
            provider=self._provider,
            model=model,
            operation=operation,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=max(0, round((self._clock() - started) * 1000)),
            error=type(error).__name__ if error is not None else None,
        )
        try:
            await self._logger.record(record)
        except Exception:
            # Telemetry is best-effort: losing a record is better than failing the user's request.
            logger.exception("Failed to record LLM call telemetry")

    async def run[T](
        self,
        operation: LLMOperation,
        model: str,
        call: Callable[[], Awaitable[tuple[T, TokenUsage, str]]],
    ) -> T:
        """Run `call` (returning result, usage and the model that answered) and record it."""
        started = self.start()
        try:
            result, usage, answered_by = await call()
        except Exception as exc:
            await self.emit(operation=operation, model=model, started=started, error=exc)
            raise
        await self.emit(operation=operation, model=answered_by, started=started, usage=usage)
        return result
