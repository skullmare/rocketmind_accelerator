"""Точка сборки ASGI-приложения.

Здесь только конфигурация приложения: подключение middleware, маршрутов,
обработчиков ошибок и управление жизненным циклом ресурсов.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import bind_log_context, clear_log_context, configure_logging, get_logger
from app.core.redis import close_redis, init_redis
from app.db.session import dispose_engine, init_engine
from app.workers.queue import close_queue, init_queue

log = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Инициализация и корректное освобождение ресурсов."""
    settings: Settings = app.state.settings

    init_engine(settings)
    init_redis(settings)
    await init_queue(settings)
    log.info("application_started", env=settings.app_env, version=app.version)

    try:
        yield
    finally:
        await close_queue()
        await close_redis()
        await dispose_engine()
        log.info("application_stopped")


def create_app() -> FastAPI:
    """Фабрика приложения."""
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="R-Accelerator API",
        description="AI-платформа развития бизнеса: центральный агент Alex и команда специализированных агентов.",
        version="1.0.0",
        lifespan=lifespan,
        # В production схема API не публикуется: меньше информации для разведки.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.state.settings = settings

    _register_middleware(app, settings)
    register_exception_handlers(app)

    app.include_router(api_router, prefix=settings.api_prefix)
    _register_health_routes(app)
    return app


def _register_middleware(app: FastAPI, settings: Settings) -> None:
    """Подключает middleware. Порядок важен: последний добавленный — внешний."""

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Присваивает запросу идентификатор и логирует его завершение."""
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:16]
        bind_log_context(request_id=request_id, path=request.url.path, method=request.method)
        started = time.monotonic()

        try:
            response: Response = await call_next(request)
        except Exception:
            log.exception("request_failed", duration_ms=int((time.monotonic() - started) * 1000))
            clear_log_context()
            raise

        duration_ms = int((time.monotonic() - started) * 1000)
        response.headers[REQUEST_ID_HEADER] = request_id
        # Потоковые ответы логирует сам поток (`sse_stream_closed`): здесь
        # `call_next` возвращается на заголовках, и длительность означала бы
        # время до первого байта, а не время жизни подписки.
        #
        # Тип берётся из заголовка, а не из `response.media_type`: наружу от
        # `BaseHTTPMiddleware` приходит его собственный `_StreamingResponse`,
        # который заголовки переносит, а `media_type` оставляет пустым. Из-за
        # этого проверка молча не срабатывала, и SSE-запросы попадали в лог
        # как обычные — с длительностью в десятки миллисекунд при подписке
        # на десятки секунд.
        if not response.headers.get("content-type", "").startswith("text/event-stream"):
            log.info("request_completed", status=response.status_code, duration_ms=duration_ms)
        clear_log_context()
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Базовые заголовки безопасности для всех ответов."""
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if request.app.state.settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    app.add_middleware(GZipMiddleware, minimum_size=1024)

    # Токены приходят в куках, поэтому CORS работает с credentials. По
    # спецификации браузер отвергает пару `Allow-Origin: *` + credentials,
    # поэтому режим "разрешено всё" реализуется через regex: middleware
    # возвращает конкретный Origin запроса, и куки продолжают работать.
    cors_options: dict[str, object] = (
        {"allow_origin_regex": ".*"}
        if settings.allow_any_origin
        else {"allow_origins": settings.cors_origins}
    )
    app.add_middleware(
        CORSMiddleware,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Last-Event-ID", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
        max_age=600,
        **cors_options,
    )
    if settings.allow_any_origin and settings.is_production:
        log.warning("cors_wildcard_in_production", hint="Укажите точный список доменов")
    if settings.is_production:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*"])


def _register_health_routes(app: FastAPI) -> None:
    """Проверки состояния для оркестратора и мониторинга."""

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        """Живость процесса. Не ходит во внешние зависимости."""
        return {"status": "ok"}

    @app.get("/health/ready", tags=["system"])
    async def readiness() -> JSONResponse:
        """Готовность обслуживать запросы: доступны БД и Redis."""
        from sqlalchemy import text

        from app.core.redis import get_redis
        from app.db.session import get_session_factory

        checks: dict[str, str] = {}
        try:
            factory = get_session_factory()
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # noqa: BLE001
            checks["database"] = f"error: {type(exc).__name__}"

        try:
            await get_redis().ping()
            checks["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            checks["redis"] = f"error: {type(exc).__name__}"

        healthy = all(value == "ok" for value in checks.values())
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={"status": "ready" if healthy else "degraded", "checks": checks},
        )


app = create_app()
