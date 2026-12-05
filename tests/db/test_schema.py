import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Base
from app.llm.telemetry import LLMCallRecord, LLMOperation
from app.repositories.llm_calls import DbCallLogger

Sessions = async_sessionmaker[AsyncSession]


async def test_migration_enables_vector_and_seeds_grains(sessions: Sessions) -> None:
    """Protects the RAG prerequisite and grain catalog; rejects a schema without pgvector."""
    async with sessions() as session:
        extension = await session.scalar(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        granos = (await session.execute(text("SELECT codigo FROM granos ORDER BY codigo"))).all()

    assert extension == "vector"
    assert [row[0] for row in granos] == ["girasol", "maiz", "soja", "trigo"]


async def test_views_exist_with_documentation(sessions: Sessions) -> None:
    """Protects documented views; rejects a migration that drops a view or its comment."""
    async with sessions() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT c.relname, obj_description(c.oid, 'pg_class') FROM pg_class c"
                    " WHERE c.relkind = 'v' AND c.relname LIKE 'v\\_%' ORDER BY c.relname"
                )
            )
        ).all()

    assert [row[0] for row in rows] == [
        "v_posicion_productor",
        "v_ultimo_precio",
        "v_variacion_diaria",
    ]
    assert all(row[1] for row in rows)


async def test_pizarra_key_treats_null_position_as_equal(sessions: Sessions) -> None:
    """Protects pizarra uniqueness; rejects two rows for one day because posicion is NULL."""
    insert = text(
        "INSERT INTO precios (fecha, grano_id, tipo, plaza, posicion, precio, moneda, fuente,"
        " es_ilustrativo) VALUES ('2026-12-03', 1, 'pizarra', 'Rosario', NULL, 1, 'ARS', 't', true)"
    )
    async with sessions() as session:
        await session.execute(insert)
        with pytest.raises(IntegrityError):
            await session.execute(insert)


async def test_db_logger_writes_llm_call_row(sessions: Sessions) -> None:
    """Protects LLM cost/latency telemetry; rejects losing the row or the failure type."""
    logger = DbCallLogger(sessions, feature="brief")
    await logger.record(
        LLMCallRecord(
            provider="fake",
            model="fake-model",
            operation=LLMOperation.GENERATE,
            input_tokens=12,
            output_tokens=None,
            latency_ms=34,
            error="QuotaExceededError",
        )
    )

    async with sessions() as session:
        row = (
            await session.execute(
                text(
                    "SELECT feature, operation, provider, model, input_tokens, output_tokens,"
                    " latency_ms, ok, error_type, created_at IS NOT NULL FROM llm_calls"
                )
            )
        ).one()

    assert tuple(row) == (
        "brief",
        "generate",
        "fake",
        "fake-model",
        12,
        None,
        34,
        False,
        "QuotaExceededError",
        True,
    )


async def test_orm_models_match_the_migration(sessions: Sessions) -> None:
    """Protects models/migration sync; rejects an ORM column the migration never created."""

    def diff(connection: Connection) -> list[object]:
        context = MigrationContext.configure(connection)
        return list(compare_metadata(context, Base.metadata))

    async with sessions() as session:
        connection = await session.connection()
        differences = await connection.run_sync(diff)

    assert differences == []
