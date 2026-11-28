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

    @field_validator("cors_origins", mode="before")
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

    @field_validator("cors_origins")
    @classmethod
    def _disallow_wildcard_origin(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError(
                "Wildcard '*' in CORS_ORIGINS is disallowed when credentials are enabled."
            )
        return value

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
