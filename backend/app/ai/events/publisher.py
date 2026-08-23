"""Удобный фасад публикации событий для агентов и оркестратора.

Агенты не должны знать про сессии БД, seq и Redis — им нужен объект,
у которого есть методы «начал», «прогресс», «закончил».

Публикация идёт через `SessionGuard`, а не напрямую в сессию: события
приходят из параллельно работающих агентов, а одна сессия не выдерживает
одновременных операций (см. `app/db/session.py`).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.ai.events.bus import EventBus
from app.ai.events.types import EventType
from app.db.session import SessionGuard


class RunEventPublisher:
    """Публикатор событий, привязанный к конкретному запуску."""

    def __init__(self, bus: EventBus, guard: SessionGuard, run_id: UUID) -> None:
        self._bus = bus
        self._guard = guard
        self._run_id = run_id

    async def emit(
        self,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
        *,
        step_key: str | None = None,
        agent_key: str | None = None,
    ) -> None:
        await self._guard.run(
            lambda session: self._bus.publish(
                session,
                run_id=self._run_id,
                event_type=event_type,
                payload=payload,
                step_key=step_key,
                agent_key=agent_key,
            )
        )

    # --- Короткие обёртки под частые события --------------------------------

    async def thinking(self, agent_key: str, agent_name: str, message: str) -> None:
        await self.emit(
            EventType.thinking_started,
            {"agent_key": agent_key, "agent_name": agent_name, "message": message},
            agent_key=agent_key,
        )

    async def planning(self, message: str, stage: str = "analyzing") -> None:
        await self.emit(
            EventType.planning,
            {"agent_key": "alex", "message": message, "stage": stage},
            agent_key="alex",
        )

    async def progress(
        self, step_key: str, agent_key: str, message: str, percent: int | None = None
    ) -> None:
        await self.emit(
            EventType.agent_progress,
            {
                "step_key": step_key,
                "agent_key": agent_key,
                "message": message,
                "percent": percent,
            },
            step_key=step_key,
            agent_key=agent_key,
        )

    async def error(
        self,
        message: str,
        *,
        code: str = "agent_error",
        step_key: str | None = None,
        agent_key: str | None = None,
        recoverable: bool = False,
    ) -> None:
        await self.emit(
            EventType.error,
            {
                "code": code,
                "message": message,
                "recoverable": recoverable,
                "step_key": step_key,
                "agent_key": agent_key,
            },
            step_key=step_key,
            agent_key=agent_key,
        )
