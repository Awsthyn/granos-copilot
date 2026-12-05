"""Liveness probe. Touches no database or LLM so it answers fast after a cold start."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


@router.get("/health", summary="Liveness probe")
async def health() -> HealthResponse:
    """Return `{"status": "ok"}` when the process is up."""
    return HealthResponse(status="ok")
