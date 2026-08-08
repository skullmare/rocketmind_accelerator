"""Доменные исключения и их отображение в HTTP-ответы.

Сервисный слой бросает доменные ошибки и ничего не знает про HTTP.
Преобразование в статус-коды живёт здесь, в одном месте.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_logger

log = get_logger(__name__)


class AppError(Exception):
    """Базовая доменная ошибка приложения."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "app_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ValidationError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "validation_error"


class AuthenticationError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "authentication_error"


class PermissionDenied(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"


class NotFound(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class Conflict(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class RateLimited(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"


class QuotaExceeded(AppError):
    """Исчерпан лимит тарифного плана (проекты, запуски, токены, стоимость)."""

    status_code = status.HTTP_402_PAYMENT_REQUIRED
    code = "quota_exceeded"


class ExternalServiceError(AppError):
    """Сбой внешней зависимости: LLM, поиск, S3."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "external_service_error"


class GuardrailViolation(AppError):
    """Сработала защита: prompt injection, запрещённый инструмент, SSRF."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "guardrail_violation"


def _error_body(code: str, message: str, details: dict[str, Any]) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details}}


def register_exception_handlers(app: FastAPI) -> None:
    """Регистрирует единый формат ошибок для всего API."""

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=_error_body(
                "validation_error",
                "Переданные данные не прошли валидацию",
                {"fields": exc.errors()},
            ),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Наружу не отдаём детали: они могут содержать внутреннюю информацию.
        log.exception("unhandled_error", path=request.url.path, error=str(exc))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_body("internal_error", "Внутренняя ошибка сервера", {}),
        )
