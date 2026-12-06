"""DB test fixtures: a disposable Postgres + pgvector, migrated with Alembic.

Locally: `docker compose up -d db-test` (default URL below). CI: a pgvector service
container sets TEST_DATABASE_URL. Without a reachable database these tests skip locally and
FAIL in CI. The schema is dropped and re-created, so only local hosts are accepted.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import create_engine, session_factory

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEST_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:54329/granos_test"
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or DEFAULT_TEST_DATABASE_URL
DATA_TABLES = (
    "precios, operaciones, productores, estimaciones_agricolas, llm_calls, briefs, "
    "documentos, chunks, agent_runs, agent_steps, agent_rate_limits, extracciones, "
    "extraccion_correcciones, extraccion_archivos, agent_feedback"
)


def _assert_disposable(url: str) -> None:
    host = make_url(url).host
    if host not in ("localhost", "127.0.0.1"):
        raise RuntimeError(f"refusing to reset a non-local database (host={host!r})")


async def _reset_schema(url: str) -> None:
    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def migrated_database() -> str:
    """Fresh schema built by running every Alembic migration once per test session."""
    _assert_disposable(TEST_DATABASE_URL)
    try:
        asyncio.run(_reset_schema(TEST_DATABASE_URL))
    except OSError as exc:
        if os.environ.get("CI"):
            pytest.fail(f"test database unreachable in CI: {exc}")
        pytest.skip(f"test database unreachable ({exc}); run `docker compose up -d db-test`")
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.attributes["database_url"] = TEST_DATABASE_URL
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    return TEST_DATABASE_URL


@pytest.fixture
async def sessions(migrated_database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Session factory over empty data tables (granos keeps its seed)."""
    engine = create_engine(migrated_database)
    async with engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {DATA_TABLES} RESTART IDENTITY CASCADE"))
    yield session_factory(engine)
    await engine.dispose()
