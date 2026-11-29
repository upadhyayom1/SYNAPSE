"""Centralized backend configuration powered by pydantic-settings."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def sanitize_connection_target(uri: str) -> str:
    """Return a credential-free connection target suitable for logs."""
    parsed = urlsplit(uri)
    host = parsed.hostname or "unknown"
    port = f":{parsed.port}" if parsed.port else ""
    path = parsed.path if parsed.path and parsed.path != "/" else ""
    scheme = parsed.scheme or "unknown"
    return f"{scheme}://{host}{port}{path}"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional backend/.env."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="RoboDebate", min_length=1)
    app_title: str = Field(default="RoboDebate API", min_length=1)
    app_version: str = Field(default="0.1.0", min_length=1)
    app_description: str = Field(
        default=(
            "Configurable multi-agent AI decision-making laboratory for "
            "simulated robotic navigation."
        ),
        min_length=1,
    )
    app_env: str = Field(default="development", min_length=1)
    app_host: str = Field(default="0.0.0.0", min_length=1)
    app_port: int = Field(default=8000, ge=1, le=65535)
    debug: bool = True
    log_level: LogLevel = "INFO"

    mongodb_uri: SecretStr = Field(default=SecretStr("mongodb://127.0.0.1:27017"))
    mongodb_database: str = Field(default="robodebate", min_length=1)
    mongodb_connect_timeout_ms: int = Field(default=5000, ge=100, le=60000)
    mongodb_server_selection_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    redis_url: SecretStr = Field(default=SecretStr("redis://127.0.0.1:6379/0"))
    redis_connect_timeout_s: float = Field(default=5.0, gt=0.0, le=60.0)
    redis_socket_timeout_s: float = Field(default=5.0, gt=0.0, le=60.0)
    redis_max_connections: int = Field(default=20, ge=1, le=500)

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    auth_cookie_secure: bool = False
    auth_absolute_s: int = Field(default=604800, ge=60)
    auth_idle_s: int = Field(default=86400, ge=30)
    api_origins: list[str] = Field(default_factory=lambda: ["http://localhost:8000"])
    request_max_bytes: int = Field(default=1_048_576, ge=4096)
    platform_namespace: str = Field(default="robodebate:v1", pattern=r"^[a-zA-Z0-9:_-]+$")
    max_active_debates_per_owner: int = Field(default=2, ge=1)
    max_active_benchmarks_per_owner: int = Field(default=1, ge=1)
    max_active_jobs: int = Field(default=100, ge=1, le=1000)
    worker_max_jobs: int = Field(default=2, ge=1, le=16)
    benchmark_max_jobs: int = Field(default=1, ge=1, le=8)
    job_timeout_s: int = Field(default=900, ge=60, le=3600)
    lease_ttl_s: int = Field(default=30, ge=10)
    hot_state_retention_s: int = Field(default=86400, ge=60)
    sse_max_connections: int = Field(default=8, ge=1, le=50)
    sse_max_connections_per_owner: int = Field(default=3, ge=1, le=10)
    sse_block_ms: int = Field(default=2000, ge=100, le=4000)
    sse_heartbeat_s: int = Field(default=15, ge=1)
    sse_auth_recheck_s: int = Field(default=15, ge=1)

    # LLM Provider settings (local Ollama default; Groq and Gemini selectable options)
    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    ollama_model_id: str = Field(default="gemma4:12b-mlx", min_length=1)
    groq_default_model_id: str = Field(default="openai/gpt-oss-120b", min_length=1)
    gemini_default_model_id: str = Field(default="gemini-2.5-flash", min_length=1)
    groq_api_key: SecretStr | None = Field(default=None)
    gemini_api_key: SecretStr | None = Field(default=None)
    llm_primary_provider: Literal["ollama", "groq", "gemini", "fake"] = "groq"
    llm_primary_model_id: str = Field(default="openai/gpt-oss-120b", min_length=1)
    llm_fallback_provider: Literal["ollama", "groq", "gemini"] | None = None
    llm_fallback_model_id: str | None = Field(default=None)
    llm_request_timeout_s: float = Field(default=120.0, gt=0.0, le=300.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # Bounded agent runtime & server-enforced debate limits
    agent_max_model_calls: int = Field(default=6, ge=1, le=20)
    agent_max_tool_calls: int = Field(default=8, ge=1, le=30)
    agent_max_tokens: int = Field(default=16000, ge=256, le=200000)
    agent_max_concurrency: int = Field(default=4, ge=1, le=16)
    min_agents: int = Field(default=2, ge=2, le=8)
    max_agents: int = Field(default=8, ge=2, le=16)
    max_rounds: int = Field(default=5, ge=1, le=10)

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("mongodb_uri")
    @classmethod
    def _validate_mongodb_uri(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not raw.startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError("MONGODB_URI must use the mongodb:// or mongodb+srv:// scheme.")
        return SecretStr(raw)

    @field_validator("redis_url")
    @classmethod
    def _validate_redis_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not raw.startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must use the redis:// or rediss:// scheme.")
        return SecretStr(raw)

    @field_validator("cors_origins", "api_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                return json.loads(raw)
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        return value

    @field_validator("cors_origins", "api_origins")
    @classmethod
    def _disallow_wildcard_origin(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError(
                "Wildcard '*' in CORS_ORIGINS is disallowed when credentials are enabled."
            )
        return value

    @field_validator("groq_api_key", "gemini_api_key", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, SecretStr) and not value.get_secret_value().strip():
            return None
        return value

    @field_validator("llm_fallback_provider", "llm_fallback_model_id", mode="before")
    @classmethod
    def _empty_optional_str_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("ollama_base_url", mode="before")
    @classmethod
    def _normalize_ollama_base_url(cls, value: Any) -> Any:
        if isinstance(value, str):
            raw = value.strip().rstrip("/")
            if raw and not raw.startswith(("http://", "https://")):
                raise ValueError("OLLAMA_BASE_URL must use http:// or https://.")
            return raw
        return value

    @property
    def has_ollama_configured(self) -> bool:
        """Return True when a local/remote Ollama base URL is configured."""
        return bool(self.ollama_base_url.strip())

    @property
    def has_groq_credentials(self) -> bool:
        """Return True when a non-empty Groq API key is configured."""
        return self.groq_api_key is not None and bool(self.groq_api_key.get_secret_value().strip())

    @property
    def has_gemini_credentials(self) -> bool:
        """Return True when a non-empty Gemini API key is configured."""
        return self.gemini_api_key is not None and bool(
            self.gemini_api_key.get_secret_value().strip()
        )

    @property
    def safe_mongodb_target(self) -> str:
        """Credential-free MongoDB endpoint summary for logging."""
        return sanitize_connection_target(self.mongodb_uri.get_secret_value())

    @property
    def safe_redis_target(self) -> str:
        """Credential-free Redis endpoint summary for logging."""
        return sanitize_connection_target(self.redis_url.get_secret_value())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
