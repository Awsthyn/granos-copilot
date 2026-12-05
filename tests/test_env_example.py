from pathlib import Path

from app.core.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"

REQUIRED_VARS = {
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
}


def _declared_vars() -> set[str]:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    return {
        line.split("=", 1)[0].strip()
        for line in lines
        if line.strip() and not line.lstrip().startswith("#")
    }


def test_env_example_lists_every_required_variable() -> None:
    """Protects onboarding; rejects an .env.example missing a variable the phase requires."""
    assert _declared_vars() >= REQUIRED_VARS


def test_env_example_only_names_real_settings() -> None:
    """Protects against drift; rejects a variable in .env.example that Settings would ignore."""
    known = {name.upper() for name in Settings.model_fields}

    assert _declared_vars() - known == set()


def test_env_example_values_load_as_valid_settings() -> None:
    """Protects the example's format; rejects values that Settings cannot parse (e.g. CORS list)."""
    settings = Settings(_env_file=ENV_EXAMPLE)  # pyright: ignore[reportCallIssue]

    assert settings.cors_origins == ["http://localhost:3000"]
