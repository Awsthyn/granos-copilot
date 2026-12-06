"""P2: the commercial assistant (tool-calling agent), streamed as SSE."""

from collections.abc import AsyncIterable
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.service import ask_agent
from app.agent.tools.base import ToolContext
from app.core.domain_config import DomainConfig
from app.llm.base import LLMProvider
from app.routers.deps import (
    enforce_agent_rate_limit,
    get_agent_llm,
    get_domain_config_dep,
    get_readonly_sessions,
    get_sessions,
    get_today,
)

router = APIRouter(tags=["agent"])


class AgentRequest(BaseModel):
    pregunta: str = Field(min_length=3, max_length=500)


@router.post(
    "/agent",
    response_class=EventSourceResponse,
    summary="Ask the commercial assistant (tools + verified numbers, SSE)",
    dependencies=[Depends(enforce_agent_rate_limit)],
)
async def ask(
    body: AgentRequest,
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
    readonly_sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_readonly_sessions)],
    llm: Annotated[LLMProvider, Depends(get_agent_llm)],
    domain: Annotated[DomainConfig, Depends(get_domain_config_dep)],
    today: Annotated[date, Depends(get_today)],
) -> AsyncIterable[ServerSentEvent]:
    """Events: `step`* {paso, tool, argumentos, etiqueta}, `token`* {texto},
    `sources` {fuentes}, `done` {run_id, cached, estado}; or `error` {code, message}.
    429 when the client IP exceeded AGENT_RATE_LIMIT_REQUESTS in the window."""
    ctx = ToolContext(readonly_sessions=readonly_sessions, embedder=llm, domain=domain, today=today)
    async for item in ask_agent(body.pregunta, sessions=sessions, llm=llm, ctx=ctx):
        yield ServerSentEvent(event=item.event, data=item.data)
