"""Container entrypoint: apply pending migrations, then serve the API.

    python -m app.scripts.start

Render Free has no pre-deploy command, so migrations run on every start (ADR-015): a no-op
when the schema is at head, serialized by an advisory lock (app/db/migration_lock.py) when
two instances start at once. If they fail, the process exits with status 1 before binding
the port: better down than serving against a half-migrated schema.
"""

import logging
from collections.abc import Callable
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config

from app.core.config import Settings, get_settings
from app.core.log_masking import install_log_masking

ROOT = Path(__file__).resolve().parents[2]

logger = logging.getLogger("app.start")


def run_migrations() -> None:
    """Upgrade to the latest revision. alembic/env.py picks DATABASE_URL_DIRECT, then
    DATABASE_URL, and raises if neither is set."""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    # alembic.ini's logging section would replace this process's logging setup.
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")


def serve(settings: Settings) -> None:
    """Run uvicorn in this process: one worker keeps it well under Render Free's 512 MB."""
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",  # inside the container; only the platform's proxy reaches it
        port=settings.port,
        workers=1,
        # The rate limit reads the client from CLIENT_IP_HEADER, never from X-Forwarded-For.
        proxy_headers=False,
        timeout_graceful_shutdown=20,
    )


def main(
    settings: Settings | None = None,
    *,
    migrate: Callable[[], None] = run_migrations,
    start_server: Callable[[Settings], None] = serve,
) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    install_log_masking()
    settings = settings or get_settings()

    logger.info("applying database migrations")
    try:
        migrate()
    except Exception:
        logger.exception("database migration failed; not starting the server")
        raise SystemExit(1) from None

    logger.info("migrations applied; starting server on port %d", settings.port)
    start_server(settings)


if __name__ == "__main__":
    main()
