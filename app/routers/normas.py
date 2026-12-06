"""P2: questions about public regulations, answered with cited passages (RAG, SSE)."""

from collections.abc import AsyncIterable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import LLMProvider
from app.routers.deps import get_rag_llm, get_sessions
from app.services.normas_ask import ask_normas
from app.services.normas_search import DEFAULT_K, MAX_K

router = APIRouter(prefix="/normas", tags=["normas"])


class AskRequest(BaseModel):
    pregunta: str = Field(min_length=3, max_length=500)
    grano: Literal["soja", "maiz", "trigo", "girasol"] | None = None
    k: int = Field(default=DEFAULT_K, ge=1, le=MAX_K)


@router.post(
    "/ask",
    response_class=EventSourceResponse,
    summary="Answer a question from the regulations, with verified citations (SSE)",
)
async def ask(
    body: AskRequest,
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
    llm: Annotated[LLMProvider, Depends(get_rag_llm)],
) -> AsyncIterable[ServerSentEvent]:
    """Events: `sources`, `token`*, `citations`, `done`; or one `error`
    (`no_results`, `quota`, `llm_error`). Show `citations.texto_verificado` as the final text."""
    async for item in ask_normas(sessions, llm, body.pregunta, grano=body.grano, k=body.k):
        yield ServerSentEvent(event=item.event, data=item.data)
