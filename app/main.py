"""FastAPI application entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.domain_config import DomainConfig, get_domain_config
from app.routers import health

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
    settings = settings or get_settings()
    domain_config = domain_config or get_domain_config()

    app = FastAPI(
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
    app.state.domain_config = domain_config
    app.include_router(health.router)
    return app


app = create_app()
