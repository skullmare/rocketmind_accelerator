"""Конфигурация приложения.

Единственный источник правды по настройкам. Всё читается из переменных окружения,
валидируется Pydantic и дальше по коду передаётся через `get_settings()`.
Секреты никогда не хардкодятся и не логируются.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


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
    # `NoDecode` отключает попытку pydantic-settings разобрать значение как JSON
    # до валидатора. Без него `CORS_ORIGINS=http://localhost:3000` роняет старт
    # приложения с SettingsError. Принимаются оба формата: список через запятую
    # и JSON-массив.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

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
    routerai_api_key: str = ""
    routerai_base_url: str = "https://routerai.ru/api/v1"
    # Дешёвая модель по умолчанию для всех агентов: стоимость запусков
    # предсказуема, а модель конкретного агента меняется в админ-панели.
    default_model: str = "openai/gpt-4.1-mini"
    # Модель служебных задач: заголовки чатов, свёртка истории диалога.
    utility_model: str = "openai/gpt-4.1-mini"

    # Модель веб-поиска. `perplexity/sonar` доступна через RouterAI, поэтому
    # отдельная интеграция с Perplexity не нужна.
    web_search_model: str = "perplexity/sonar"
    # Модель эмбеддингов — тоже из каталога RouterAI.
    embedding_model: str = "openai/text-embedding-3-small"
    # Размерность должна совпадать с типом колонки `document_chunks.embedding`
    # (см. EMBEDDING_DIM). Смена модели на другую размерность требует миграции
    # и переиндексации баз знаний.
    embedding_dimensions: int = 1536

    # --- S3 -----------------------------------------------------------------
    # Адрес, по которому к хранилищу обращается backend.
    s3_endpoint_url: str = "https://s3.timeweb.cloud"
    # Адрес для временных ссылок, которые открывает браузер. Отличается от
    # предыдущего при локальной разработке: backend ходит в MinIO по имени
    # сервиса (http://minio:9000), а браузеру нужен http://localhost:9000.
    s3_public_endpoint_url: str = ""
    s3_region: str = "ru-1"
    s3_bucket: str = "raccel-files"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_presigned_ttl_seconds: int = 300
    max_upload_size_mb: int = 25

    # --- Биллинг ------------------------------------------------------------
    # Курса валют здесь нет: RouterAI публикует цены сразу в рублях, поэтому
    # стоимость работы моделей и баланс компании выражены в одной валюте.
    yookassa_shop_id: str = ""
    yookassa_secret_key: str = ""
    #: Куда ЮKassa возвращает пользователя после оплаты.
    yookassa_return_url: str = "http://localhost:3000/billing"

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
    # Потолок стоимости одного запуска. Цены RouterAI рублёвые, поэтому
    # предохранитель тоже задаётся в рублях.
    run_max_cost_rub: float = 500.0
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
    def _parse_origins(cls, value: object) -> object:
        """Разбирает CORS_ORIGINS: JSON-массив или список через запятую."""
        if not isinstance(value, str):
            return value

        raw = value.strip()
        # Часть парсеров .env оставляет обрамляющие кавычки в значении —
        # снимаем их, иначе `'["*"]'` было бы принято за имя домена.
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
            raw = raw[1:-1].strip()

        if raw.startswith("["):
            import json

            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    'CORS_ORIGINS: некорректный JSON. Пример: ["*"] или '
                    "https://app.example.com,https://admin.example.com"
                ) from exc
            return [str(item).strip() for item in parsed if str(item).strip()]

        return [item.strip() for item in raw.split(",") if item.strip()]

    @field_validator("cookie_domain", mode="before")
    @classmethod
    def _clean_cookie_domain(cls, value: object) -> object:
        """Проверяет домен куки: он попадает в заголовок, а тот только latin-1.

        Значение приходит из .env, где легко получить мусор: парсер Compose
        не отбрасывает комментарий в строке с пустым значением, и он целиком
        становится доменом. Без проверки ошибка всплывала бы кодом 500 при
        входе — в момент, когда сервер уже принимает пользователей.
        """
        if not isinstance(value, str):
            return value

        domain = value.strip()
        if not domain or domain.startswith("#"):
            return None

        try:
            domain.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError(
                f"COOKIE_DOMAIN содержит не-ASCII символы: {domain!r}. "
                "Оставьте значение пустым или укажите домен вида example.com; "
                "кириллический домен записывается в punycode (xn--…). "
                "Комментарий должен быть на отдельной строке."
            ) from exc
        return domain

    @property
    def s3_browser_endpoint(self) -> str:
        """Адрес хранилища для ссылок, открываемых пользователем."""
        return self.s3_public_endpoint_url or self.s3_endpoint_url

    @property
    def allow_any_origin(self) -> bool:
        """Разрешён ли доступ с любого источника (`CORS_ORIGINS=["*"]`)."""
        return "*" in self.cors_origins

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
