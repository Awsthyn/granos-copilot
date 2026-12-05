import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings

TOKEN = "test-brief-token-123"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": TOKEN},
    ],
)
def test_brief_requires_the_bearer_token(headers: dict[str, str]) -> None:
    """Protects the brief endpoint; rejects calls without the exact Bearer token (401)."""
    client = TestClient(create_app(make_settings(brief_api_token=TOKEN)))

    response = client.get("/brief/daily", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_brief_is_closed_when_no_token_is_configured() -> None:
    """Protects against an open endpoint by misconfiguration; rejects serving without a token."""
    client = TestClient(create_app(make_settings()))

    response = client.get("/brief/daily", headers={"Authorization": "Bearer anything"})

    assert response.status_code == 503


def test_valid_token_passes_auth_and_reports_missing_database() -> None:
    """Protects auth ordering; rejects a valid token being refused (DB absence gives 503)."""
    client = TestClient(create_app(make_settings(brief_api_token=TOKEN)))

    response = client.get("/brief/daily", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 503
    assert response.json()["detail"] == "DATABASE_URL is not configured"
