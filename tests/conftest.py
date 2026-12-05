import socket
from collections.abc import Callable
from typing import Any

import pytest

from app.core.config import Settings

_ENV_VARS = (
    "LLM_PROVIDER",
    "GEMINI_API_KEY",
    "GEMINI_CHAT_MODEL",
    "GEMINI_EMBED_MODEL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "DATABASE_URL",
    "DATABASE_URL_DIRECT",
    "CORS_ORIGINS",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "BRIEF_API_TOKEN",
    "A3_BASE_URL",
    "A3_USERNAME",
    "A3_PASSWORD",
    "A3_ACCOUNT",
)

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", None, ""})


class ExternalNetworkError(RuntimeError):
    """A unit test tried to resolve a non-local host (e.g. a real LLM API)."""


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's real keys and settings out of every test."""
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _block_external_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unit tests never reach a real API: resolving any non-local host fails loudly.

    Tests marked `eval` (run by hand) are exempt.
    """
    if request.node.get_closest_marker("eval") is not None:
        return
    real_getaddrinfo: Callable[..., Any] = socket.getaddrinfo

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name not in _LOCAL_HOSTS:
            raise ExternalNetworkError(f"unit tests must not reach the network (host={name!r})")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)


def make_settings(**overrides: object) -> Settings:
    """Settings built only from explicit values, never from a local .env file."""
    return Settings(_env_file=None, **overrides)  # pyright: ignore[reportCallIssue, reportArgumentType]
