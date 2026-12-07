"""A Postgres advisory lock around Alembic migrations.

Render Free has no pre-deploy step, so the container migrates on start (ADR-015). Two
instances starting at once (a deploy overlapping a restart) would run the same DDL twice;
the lock makes the second one wait, then find the schema at head and do nothing.

The lock is session-level: it lives on the connection, survives the commits Alembic makes,
and Postgres drops it if the process dies mid-migration.
"""

import asyncio
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# Any fixed 64-bit key, the same in every process that migrates this database ("granos").
MIGRATION_LOCK_KEY = 0x6772616E6F73
LOCK_WAIT_SECONDS = 120.0
POLL_SECONDS = 1.0


class MigrationLockTimeoutError(RuntimeError):
    """Another process held the migration lock for longer than the wait allows."""


@asynccontextmanager
async def migration_lock(
    connection: AsyncConnection,
    *,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = POLL_SECONDS,
) -> AsyncGenerator[None]:
    """Hold the migration lock on `connection` for the duration of the block.

    Polls with pg_try_advisory_lock instead of blocking, so a stuck holder ends in a clear
    error after `wait_seconds` rather than a container that hangs until Render kills it.
    """
    deadline = time.monotonic() + wait_seconds
    while True:
        acquired = await connection.scalar(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": MIGRATION_LOCK_KEY}
        )
        # End the implicit transaction: Alembic must start its own on this connection.
        await connection.commit()
        if acquired:
            break
        if time.monotonic() >= deadline:
            raise MigrationLockTimeoutError(
                f"another process held the migration lock for over {wait_seconds:.0f} s"
            )
        await asyncio.sleep(poll_seconds)
    try:
        yield
    finally:
        await connection.execute(
            text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK_KEY}
        )
        await connection.commit()
