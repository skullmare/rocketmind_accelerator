"""Признак жизни хода.

Ход выполняется в воркере, а его состояние показывает интерфейс. Между ними
нет прямой связи: если воркер умер (перезапуск контейнера, OOM, потерянная
задача очереди), запись хода навсегда останется в статусе «выполняется», а
интерфейс — с вечной плашкой «Alex думает».

Решение — короткоживущий ключ в Redis, который воркер обновляет, пока
действительно работает:

    воркер ──каждые N секунд──▶ [redis: run:alive:{id}, TTL 90с]
                                          │
    API / уборщик ──────читает────────────┘  нет ключа → ходом никто не занят

Ключ намеренно с TTL, а не с явным удалением: смерть процесса не оставляет
после себя ложного «жив».
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.logging import get_logger

log = get_logger(__name__)

#: Сколько ключ живёт без обновления. Заметно больше периода обновления,
#: чтобы пауза на длинном вызове модели не выглядела как смерть воркера.
DEFAULT_TTL_SECONDS = 90


class RunHeartbeat:
    """Отметка «ходом кто-то занят» в Redis."""

    def __init__(self, redis: Any, run_id: UUID, *, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self._redis = redis
        self._key = f"run:alive:{run_id}"
        self._ttl = ttl_seconds

    async def touch(self) -> None:
        """Продлевает отметку. Недоступность Redis не должна ронять ход."""
        try:
            await self._redis.setex(self._key, self._ttl, "1")
        except Exception as exc:  # noqa: BLE001 - отметка не критична для работы
            log.warning("heartbeat_touch_failed", error=str(exc))

    async def is_alive(self) -> bool:
        """Занят ли ход прямо сейчас.

        При недоступности Redis отвечает «жив»: закрыть работающий ход
        по ошибке хуже, чем оставить зависший до следующей уборки.
        """
        try:
            return bool(await self._redis.get(self._key))
        except Exception as exc:  # noqa: BLE001
            log.warning("heartbeat_read_failed", error=str(exc))
            return True

    async def clear(self) -> None:
        try:
            await self._redis.delete(self._key)
        except Exception:  # noqa: BLE001
            return
