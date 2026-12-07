"""Shared FastAPI dependencies: settings, DB sessions, LLM factory, clock and auth."""

import hashlib
import logging
import secrets
from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.domain_config import DomainConfig
from app.llm.base import LLMProvider
from app.llm.errors import LLMConfigError
from app.llm.factory import build_llm_provider
from app.repositories.agent_runs import hit_rate_limit
from app.repositories.llm_calls import DbCallLogger
from app.services.daily_brief import LLMFactory

# The brokerage's calendar: "today's brief" is today in Buenos Aires, wherever the server runs.
BUSINESS_TZ = ZoneInfo("America/Argentina/Buenos_Aires")

_bearer = HTTPBearer(auto_error=False)

logger = logging.getLogger(__name__)
# CLIENT_IP_HEADER names already reported missing in this process (see client_ip).
_warned_missing_headers: set[str] = set()


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_sessions(request: Request) -> async_sessionmaker[AsyncSession]:
    sessions: async_sessionmaker[AsyncSession] | None = request.app.state.sessions
    if sessions is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "DATABASE_URL is not configured")
    return sessions


def get_readonly_sessions(
    request: Request,
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
) -> async_sessionmaker[AsyncSession]:
    """Sessions for agent tools: the read-only role if configured, else the main pool (tools
    still run in READ ONLY transactions, see app/db/session.py)."""
    readonly: async_sessionmaker[AsyncSession] | None = request.app.state.readonly_sessions
    return readonly if readonly is not None else sessions


def get_domain_config_dep(request: Request) -> DomainConfig:
    domain: DomainConfig = request.app.state.domain_config
    return domain


def get_today() -> date:
    return datetime.now(BUSINESS_TZ).date()


def get_brief_llm_factory(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
) -> LLMFactory:
    """Builds the provider only when a brief is actually generated (not for cached ones)."""

    def factory() -> LLMProvider:
        try:
            return build_llm_provider(settings, DbCallLogger(sessions, feature="brief"))
        except LLMConfigError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None

    return factory


def get_rag_llm(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
) -> LLMProvider:
    """Chat + embeddings for /normas. Building it makes no call; 503 if keys are missing."""
    try:
        return build_llm_provider(settings, DbCallLogger(sessions, feature="rag"))
    except LLMConfigError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


def get_agent_llm(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
) -> LLMProvider:
    """Chat, tool calling and embeddings for /agent. Building it makes no call."""
    try:
        return build_llm_provider(settings, DbCallLogger(sessions, feature="agent"))
    except LLMConfigError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


def get_extraction_llm(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
) -> LLMProvider:
    """Structured output for /extractions. Building it makes no call."""
    try:
        return build_llm_provider(settings, DbCallLogger(sessions, feature="extraction"))
    except LLMConfigError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


def client_ip(request: Request, header: str) -> str:
    """The client address: `header` when configured and sent, else the socket peer.

    Behind Render every socket peer is the proxy, so without CLIENT_IP_HEADER all visitors
    would share one rate-limit budget. X-Forwarded-For is not used: its first entry is
    whatever the client wrote.
    """
    if header:
        value = request.headers.get(header, "").strip()
        if value:
            return value
        if header not in _warned_missing_headers:
            # Once per process: on Render it means the edge stopped sending the header and
            # every visitor now shares one budget (ADR-015).
            _warned_missing_headers.add(header)
            logger.warning(
                "CLIENT_IP_HEADER %s missing from a request; rate limit falls back to the "
                "socket peer",
                header,
            )
    return request.client.host if request.client else "unknown"


async def enforce_agent_rate_limit(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
    sessions: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)],
) -> None:
    """429 past AGENT_RATE_LIMIT_REQUESTS per client IP per window, counting every request that
    spends LLM quota (/agent and /extractions share the budget). The IP is hashed before it
    is stored."""
    host = client_ip(request, settings.client_ip_header)
    client_key = hashlib.sha256(host.encode()).hexdigest()
    window = settings.agent_rate_limit_window_seconds
    async with sessions.begin() as session:
        hits = await hit_rate_limit(session, client_key, window)
    if hits > settings.agent_rate_limit_requests:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "demasiadas consultas; probá más tarde",
            headers={"Retry-After": str(window)},
        )


def require_brief_token(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    """`Authorization: Bearer <BRIEF_API_TOKEN>`. Without a configured token the route is closed."""
    expected = settings.brief_api_token.get_secret_value() if settings.brief_api_token else ""
    if not expected:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "BRIEF_API_TOKEN is not configured"
        )
    supplied = (
        credentials.credentials if credentials and credentials.scheme.lower() == "bearer" else ""
    )
    if not secrets.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "invalid or missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
