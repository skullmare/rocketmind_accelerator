"""Структурное логирование.

Логи пишутся в JSON (production) или в человекочитаемом виде (development).
Контекст запроса (request_id, user_id, company_id, run_id) привязывается через
contextvars и автоматически попадает в каждую запись — это даёт сквозную
корреляцию HTTP-запроса, фоновой задачи и AI-запуска.
"""

from __future__ import annotations

import logging
import sys
import traceback as tb
from typing import Any

import structlog

from app.core.config import Settings

_SENSITIVE_KEYS = {
    "password",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "authorization",
    "secret",
    "otp",
    "code",
    "system_prompt",
    "reasoning",
}


def _redact_sensitive(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Вырезает секреты из логов до того, как они будут записаны."""
    for key in list(event_dict):
        if key.lower() in _SENSITIVE_KEYS:
            event_dict[key] = "[redacted]"
    return event_dict


def _compact_exception(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Сворачивает исключение в одну понятную строку.

    Полный traceback в консоли разработки заслоняет собой суть: чаще всего
    нужны тип ошибки, сообщение и место, где она возникла. Traceback остаётся
    доступным при `DEBUG=true` — там он и нужен.
    """
    exc_info = event_dict.pop("exc_info", None)
    if not exc_info:
        return event_dict

    if exc_info is True:
        exc_info = sys.exc_info()
    if not isinstance(exc_info, tuple) or exc_info[0] is None:
        return event_dict

    exc_type, exc_value, traceback = exc_info
    frames = tb.extract_tb(traceback)
    # Последний кадр из кода приложения информативнее самого глубокого:
    # он показывает, где ошибка возникла у нас, а не внутри библиотеки.
    own = [frame for frame in frames if "/app/" in frame.filename] or frames

    event_dict["error"] = f"{exc_type.__name__}: {exc_value}"
    if own:
        last = own[-1]
        location = last.filename.split("/app/")[-1]
        event_dict["at"] = f"{location}:{last.lineno} in {last.name}"
    return event_dict


def _drop_internal_keys(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Убирает служебные поля, которые засоряют консоль разработчика."""
    for key in ("stack", "stack_info", "pathname", "lineno", "thread", "process"):
        event_dict.pop(key, None)
    return event_dict


def configure_logging(settings: Settings) -> None:
    """Настраивает structlog и стандартный logging единообразно.

    В production — машинный JSON со всеми подробностями. В разработке —
    компактный человекочитаемый вывод: одна строка на событие, ошибка
    свёрнута до «тип: сообщение» и места возникновения.
    """
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)
    for noisy in ("uvicorn.access", "botocore", "aiobotocore", "httpx", "httpcore", "asyncio"):
        logging.getLogger(noisy).setLevel(max(level, logging.WARNING))

    processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
    ]

    if settings.is_production:
        processors += [
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            _redact_sensitive,
            structlog.processors.JSONRenderer(),
        ]
    else:
        processors += [
            structlog.processors.TimeStamper(fmt="%H:%M:%S"),
            _redact_sensitive,
            _drop_internal_keys,
            # При DEBUG=true traceback показывается целиком, иначе — сводка.
            structlog.processors.format_exc_info if settings.debug else _compact_exception,
            structlog.dev.ConsoleRenderer(colors=True, sort_keys=False),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Возвращает логгер с привязанным именем модуля."""
    return structlog.get_logger(name)


def bind_log_context(**values: Any) -> None:
    """Добавляет значения в контекст логов текущей задачи/запроса."""
    structlog.contextvars.bind_contextvars(**values)


def clear_log_context() -> None:
    structlog.contextvars.clear_contextvars()
