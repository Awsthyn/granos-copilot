from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings


def test_health_returns_ok() -> None:
    """Protects the liveness probe; rejects any non-200 or a body other than {"status": "ok"}."""
    client = TestClient(create_app(make_settings()))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_metadata_describes_a_fictional_prototype() -> None:
    """Protects /docs metadata; rejects a missing title or dropping the fictional-company notice."""
    schema = TestClient(create_app(make_settings())).get("/openapi.json").json()

    assert schema["info"]["title"] == "granos-copilot API"
    assert "fictional" in schema["info"]["description"]
    assert "investment advice" in schema["info"]["description"]


def test_settings_split_comma_separated_cors_origins() -> None:
    """Protects CORS_ORIGINS parsing; rejects treating the comma-separated string as one origin."""
    settings = make_settings(cors_origins="http://localhost:3000, https://granos.example.com")

    assert settings.cors_origins == ["http://localhost:3000", "https://granos.example.com"]


def test_cors_allows_only_configured_origins() -> None:
    """Protects the browser boundary; rejects allowing an origin not listed in CORS_ORIGINS."""
    client = TestClient(create_app(make_settings(cors_origins="http://localhost:3000")))

    allowed = client.get("/health", headers={"Origin": "http://localhost:3000"})
    denied = client.get("/health", headers={"Origin": "https://evil.example.com"})

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in denied.headers
