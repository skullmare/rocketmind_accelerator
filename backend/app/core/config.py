"""Конфигурация приложения.

Единственный источник правды по настройкам. Всё читается из переменных окружения,
валидируется Pydantic и дальше по коду передаётся через `get_settings()`.
Секреты никогда не хардкодятся и не логируются.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppEnv(StrEnum):
    development = "development"
    staging = "staging"
    production = "production"


class Settings(BaseSettings):
    """Настройки приложения, собранные из окружения."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Общее --------------------------------------------------------------
    app_env: AppEnv = AppEnv.development
    app_name: str = "R-Accelerator"
    log_level: str = "INFO"
    debug: bool = False
    api_prefix: str = "/api/v1"

    frontend_url: str = "http://localhost:3000"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- Безопасность -------------------------------------------------------
    jwt_secret: str = "insecure-development-secret-change-me"
    jwt_algorithm: str = "HS256"
    secret_encryption_key: str = ""
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 30
    cookie_secure: bool = False
    cookie_domain: str | None = None
    otp_ttl_seconds: int = 600
    otp_max_attempts: int = 5

    # --- Инфраструктура -----------------------------------------------------
    database_url: str = "postgresql+asyncpg://raccel:raccel@localhost:5432/raccel"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    redis_url: str = "redis://localhost:6379/0"

    # --- LLM ----------------------------------------------------------------
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    default_model: str = "anthropic/claude-sonnet-4.5"
    planner_model: str = "anthropic/claude-sonnet-4.5"
    utility_model: str = "openai/gpt-4.1-mini"

    # --- Embeddings ---------------------------------------------------------
    embedding_provider: str = "openai"
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    # --- WebSearch ----------------------------------------------------------
    perplexity_api_key: str = ""
    perplexity_base_url: str = "https://api.perplexity.ai"
    perplexity_model: str = "sonar"

    # --- S3 -----------------------------------------------------------------
    s3_endpoint_url: str = "https://s3.timeweb.cloud"
    s3_region: str = "ru-1"
    s3_bucket: str = "raccel-files"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_presigned_ttl_seconds: int = 300
    max_upload_size_mb: int = 25

    # --- Почта --------------------------------------------------------------
    email_backend: str = "console"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@rocketmin.ai"
    smtp_tls: bool = True

    # --- Предохранители запусков -------------------------------------------
    run_max_steps: int = 24
    run_max_parallel: int = 4
    run_max_tool_iterations: int = 6
    run_max_depth: int = 3
    run_max_cost_usd: float = 5.0
    run_timeout_seconds: int = 1800
    agent_timeout_seconds: int = 300
    llm_request_timeout_seconds: int = 120
    tool_timeout_seconds: int = 60

    # --- Rate limiting ------------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_default: str = "120/minute"
    rate_limit_auth: str = "10/minute"
    rate_limit_runs: str = "20/hour"

    # --- Прочее -------------------------------------------------------------
    bootstrap_admin_email: str = "admin@rocketmin.ai"
    sse_heartbeat_seconds: int = 15
    sse_max_connection_seconds: int = 3600

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Позволяет задавать CORS_ORIGINS строкой через запятую."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.production

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Кэшированный доступ к настройкам (один экземпляр на процесс)."""
    return Settings()
