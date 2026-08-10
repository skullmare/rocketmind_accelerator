"""Мелкие правила обращения с фоновыми задачами asyncio."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.logging import get_logger

log = get_logger(__name__)


def report_task_failure(task: asyncio.Task[Any], event: str) -> None:
    """Забирает исключение завершённой задачи и пишет его в лог.

    Задача, чьё исключение никто не прочитал, всплывает при сборке мусора
    сообщением «Task exception was never retrieved» — без запуска, без агента,
    без времени, то есть без всего, по чему можно было бы понять причину.
    Здесь та же ошибка попадает в структурный лог с контекстом хода.

    Незавершённые и снятые задачи пропускаются: у первых результата ещё нет,
    у вторых он не считается ошибкой.
    """
    if not task.done() or task.cancelled():
        return
    error = task.exception()
    if error is not None:
        log.warning(event, error=str(error))
