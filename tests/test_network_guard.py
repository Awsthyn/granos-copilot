import socket

import pytest

from tests.conftest import ExternalNetworkError


@pytest.mark.parametrize(
    "host", ["generativelanguage.googleapis.com", "api.anthropic.com", b"example.com"]
)
def test_unit_tests_cannot_resolve_external_hosts(host: str | bytes) -> None:
    """Protects the no-real-LLM rule; rejects a unit test that could reach a real API host."""
    with pytest.raises(ExternalNetworkError):
        socket.getaddrinfo(host, 443)


def test_localhost_is_still_reachable() -> None:
    """Protects local test infra (test DB, ASGI); rejects a guard that also blocks localhost."""
    assert socket.getaddrinfo("localhost", 5432)
