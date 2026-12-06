"""What every agent tool is: a Pydantic input, a Pydantic output with its sources, and code.

The model only chooses a tool and its arguments. Arguments are validated against the input
model before anything runs; queries are parameterized (ADR-002).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.domain_config import DomainConfig
from app.llm.base import Embedder, ToolSpec


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolOutput(BaseModel):
    """Every result says where its numbers come from."""

    fuentes: list[str] = Field(
        description="Fuente de cada dato: documento y página, o tabla y fecha."
    )


class ToolError(Exception):
    """An expected failure the model should read and act on (bad range, unknown grain...)."""


@dataclass(frozen=True, slots=True)
class ToolContext:
    readonly_sessions: async_sessionmaker[AsyncSession]
    embedder: Embedder
    domain: DomainConfig
    today: date


@dataclass(frozen=True, slots=True)
class AgentTool[I: ToolInput, O: ToolOutput]:
    name: str
    description: str
    etiqueta: str  # progress label for the UI: "consultando precios..."
    input_model: type[I]
    output_model: type[O]
    run: Callable[[ToolContext, I], Awaitable[O]]

    def spec(self) -> ToolSpec:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(name=self.name, description=self.description, parameters=schema)

    async def execute(self, ctx: ToolContext, arguments: dict[str, Any]) -> O:
        """Validate `arguments` (raises pydantic.ValidationError) and run the tool."""
        return await self.run(ctx, self.input_model.model_validate(arguments))


AnyTool = AgentTool[Any, Any]
