"""Database-backed LLM call logger: one `llm_calls` row per logical LLM call."""

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import LLMCall
from app.llm.telemetry import LLMCallRecord

Feature = Literal["brief", "agent", "extraction", "rag"]


class DbCallLogger:
    """Implements `LLMCallLogger`. Writes in its own short transaction, so a failed request
    still leaves its telemetry; failures here are swallowed by `CallRecorder`."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], feature: Feature) -> None:
        self._sessions = sessions
        self._feature: Feature = feature

    async def record(self, call: LLMCallRecord) -> None:
        async with self._sessions.begin() as session:
            session.add(
                LLMCall(
                    feature=self._feature,
                    operation=call.operation.value,
                    provider=call.provider,
                    model=call.model,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    latency_ms=call.latency_ms,
                    ok=call.error is None,
                    error_type=call.error,
                )
            )
