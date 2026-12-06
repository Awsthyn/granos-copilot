"""FastAPI application entry point."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings, get_settings
from app.core.domain_config import DomainConfig, get_domain_config
from app.core.log_masking import install_log_masking
from app.db.session import create_engine, session_factory
from app.routers import agent, brief, extractions, health, normas, usage

DESCRIPTION = """
AI copilot for the trading desk of a **fictional** Argentine grain brokerage.
Portfolio prototype: the company, people and documents are invented; market data
and regulations, when used, are public and cited.

- **P1** — daily market brief for producers (orchestrated by n8n).
- **P2** — commercial assistant: prices, quality discounts, sold position and
  futures hedging scenarios, with deterministic tools and RAG over public rules.
- **P3** — sales confirmation intake: structured extraction with validations
  and mandatory human review.

Nothing this API returns is investment advice.
"""


def create_app(
    settings: Settings | None = None, domain_config: DomainConfig | None = None
) -> FastAPI:
    """Build the FastAPI app. Accepts explicit settings so tests can inject their own.

    Loads the domain files in `config/` first: if one lacks its source, version or page,
    this raises `DomainConfigError` and the server does not start.
    """
    install_log_masking()
    settings = settings or get_settings()
    domain_config = domain_config or get_domain_config()

    # The engine connects lazily: building it here opens no connection, so /health stays fast
    # after a cold start and the app boots without a database (DB routes answer 503).
    engine: AsyncEngine | None = None
    if settings.database_url and settings.database_url.get_secret_value():
        engine = create_engine(settings.database_url.get_secret_value())
    # Read-only role for the agent's tools (P2). Without it, tools share the main pool.
    readonly_engine: AsyncEngine | None = None
    if settings.database_url_readonly and settings.database_url_readonly.get_secret_value():
        readonly_engine = create_engine(settings.database_url_readonly.get_secret_value())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        yield
        for disposable in (engine, readonly_engine):
            if disposable is not None:
                await disposable.dispose()

    app = FastAPI(
        lifespan=lifespan,
        title="granos-copilot API",
        summary="AI copilot prototype for a fictional Argentine grain brokerage.",
        description=DESCRIPTION,
        version="0.1.0",
        license_info={"name": "Prototype — fictional company, not investment advice"},
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )
    app.state.settings = settings
    app.state.domain_config = domain_config
    app.state.sessions = session_factory(engine) if engine is not None else None
    app.state.readonly_sessions = (
        session_factory(readonly_engine) if readonly_engine is not None else None
    )
    app.include_router(health.router)
    app.include_router(brief.router)
    app.include_router(normas.router)
    app.include_router(agent.router)
    app.include_router(extractions.router)
    app.include_router(usage.router)
    return app


app = create_app()
