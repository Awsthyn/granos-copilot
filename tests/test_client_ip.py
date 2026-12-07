from starlette.requests import Request

from app.routers.deps import client_ip


def _request(headers: dict[str, str], peer: str = "10.0.0.1") -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/agent",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": (peer, 1234),
        }
    )


def test_configured_edge_header_names_the_client() -> None:
    """Protects per-visitor budgets on Render; rejects every visitor sharing the proxy's IP."""
    request = _request({"CF-Connecting-IP": "200.1.2.3"})

    assert client_ip(request, "CF-Connecting-IP") == "200.1.2.3"


def test_header_is_ignored_when_not_configured() -> None:
    """Protects the rate limit locally; rejects a client choosing its own IP via a header."""
    request = _request({"CF-Connecting-IP": "1.1.1.1", "X-Forwarded-For": "2.2.2.2"})

    assert client_ip(request, "") == "10.0.0.1"


def test_missing_configured_header_falls_back_to_the_peer() -> None:
    """Protects requests that skip the edge; rejects an empty key shared by all of them."""
    request = _request({})

    assert client_ip(request, "CF-Connecting-IP") == "10.0.0.1"
