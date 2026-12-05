from tests.conftest import make_settings
from tests.test_env_example import ENV_EXAMPLE, _declared_vars  # pyright: ignore[reportPrivateUsage]

A3_VARS = {"A3_BASE_URL", "A3_USERNAME", "A3_PASSWORD", "A3_ACCOUNT"}


def test_env_example_lists_a3_variables() -> None:
    """Protects onboarding for futures ingestion; rejects an .env.example without the A3 vars."""
    assert _declared_vars() >= A3_VARS, f"missing in {ENV_EXAMPLE.name}"


def test_a3_password_never_appears_in_settings_repr() -> None:
    """Protects the A3 credential; rejects a Settings repr or dump that exposes the password."""
    settings = make_settings(a3_username="user", a3_password="s3cr3t-$value")

    assert "s3cr3t-$value" not in repr(settings)
    assert "s3cr3t-$value" not in str(settings.model_dump())
    assert settings.a3_password is not None
    assert settings.a3_password.get_secret_value() == "s3cr3t-$value"


def test_a3_defaults_point_to_remarkets_without_credentials() -> None:
    """Protects safe defaults; rejects shipping credentials or a non-test base URL by default."""
    settings = make_settings()

    assert settings.a3_base_url == "https://api.remarkets.primary.com.ar"
    assert (settings.a3_username, settings.a3_password, settings.a3_account) == (None, None, None)
