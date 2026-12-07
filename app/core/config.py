"""Application settings, loaded only from environment variables (and a local .env)."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

LLMProviderName = Literal["gemini", "anthropic"]


class Settings(BaseSettings):
    """Typed view of the process environment.

    Secrets are `SecretStr` so they never show up in reprs or logs.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM provider selection
    llm_provider: LLMProviderName = "gemini"
    llm_timeout_seconds: float = Field(default=60.0, gt=0)

    # Gemini (also used for embeddings when the chat provider is Anthropic)
    gemini_api_key: SecretStr | None = None
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"

    # Anthropic (optional)
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-haiku-5-5"
    anthropic_max_tokens: int = Field(default=16000, gt=0)

    # Database. DATABASE_URL is the pooled URL used by the API; DATABASE_URL_DIRECT
    # (non-pooled) is used by migrations. Used from phase C2 on.
    database_url: SecretStr | None = None
    database_url_direct: SecretStr | None = None
    # P2 agent tools run with a read-only login role (member of granos_readonly, see README).
    # Unset: tools use DATABASE_URL, still inside READ ONLY transactions with a timeout.
    database_url_readonly: SecretStr | None = None

    # P2 agent: questions per client IP per window (fixed window, counted in Postgres).
    agent_rate_limit_requests: int = Field(default=20, gt=0)
    agent_rate_limit_window_seconds: int = Field(default=3600, gt=0)

    # HTTP
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list[str])
    # Port the server listens on (Render sets PORT; app/scripts/start.py reads it).
    port: int = Field(default=8000, gt=0, lt=65536)
    # A header the edge proxy always overwrites with the client address, used for the agent's
    # per-IP rate limit. On Render (behind Cloudflare): CF-Connecting-IP. Leave empty where no
    # such proxy is in front: anyone could send the header and pick their own address.
    client_ip_header: str = ""

    # P1 daily brief: delivery (Telegram) and the token n8n sends to trigger it.
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    brief_api_token: SecretStr | None = None

    # A3 Mercados API (futures settlement prices). The default base URL is the
    # reMarkets test environment; its data must be verified against A3's official
    # settlement prices before being treated as real (see docs/DECISIONS.md).
    a3_base_url: str = "https://api.remarkets.primary.com.ar"
    a3_username: str | None = None
    a3_password: SecretStr | None = None
    a3_account: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: object) -> object:
        """Accept a comma-separated string such as `http://a.com,http://b.com`."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
