import pytest

from app.db.migration_lock import MigrationLockTimeoutError, migration_lock
from app.db.session import create_engine


async def test_second_migrator_waits_while_the_lock_is_held(migrated_database: str) -> None:
    """Protects concurrent starts on Render; rejects two processes running DDL at the same time."""
    engine = create_engine(migrated_database)
    try:
        async with engine.connect() as holder, engine.connect() as other:
            async with migration_lock(holder):
                with pytest.raises(MigrationLockTimeoutError):
                    async with migration_lock(other, wait_seconds=0.3, poll_seconds=0.1):
                        pass
            # Released at the end of the block: the next migrator gets it at once.
            async with migration_lock(other, wait_seconds=0):
                pass
    finally:
        await engine.dispose()
