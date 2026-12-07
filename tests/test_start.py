import pytest

from app.core.config import Settings
from app.scripts.start import main
from tests.conftest import make_settings


def test_server_does_not_start_when_migrations_fail() -> None:
    """Protects against a half-migrated schema; rejects serving after a failed upgrade."""
    started: list[Settings] = []

    def failing_migrate() -> None:
        raise RuntimeError("migration exploded")

    with pytest.raises(SystemExit) as exc_info:
        main(make_settings(), migrate=failing_migrate, start_server=started.append)

    assert exc_info.value.code == 1
    assert started == []


def test_server_starts_after_migrations_with_the_configured_port() -> None:
    """Protects the start order and Render's PORT; rejects serving before migrating or on 8000."""
    calls: list[str] = []
    settings = make_settings(port=10000)

    def migrate() -> None:
        calls.append("migrate")

    def start_server(s: Settings) -> None:
        calls.append(f"serve:{s.port}")

    main(settings, migrate=migrate, start_server=start_server)

    assert calls == ["migrate", "serve:10000"]
