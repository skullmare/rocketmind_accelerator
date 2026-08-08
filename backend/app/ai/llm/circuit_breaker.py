"""Circuit breaker для внешних зависимостей.

Если провайдер лежит, бессмысленно продолжать долбить его каждым шагом
запуска: это тратит время пользователя и деньги на таймауты. После N подряд
идущих отказов «предохранитель» размыкается на cooldown-период, и вызовы
отклоняются сразу.

Состояние хранится в Redis, поэтому работает на нескольких инстансах.
"""

from __future__ import annotations

from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.errors import ExternalServiceError
from app.core.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class CircuitBreakerConfig:
    failure_threshold: int = 5
    cooldown_seconds: int = 60
    window_seconds: int = 120


class CircuitBreaker:
    """Счётчик отказов внешнего сервиса с автоматическим восстановлением."""

    def __init__(self, redis: Redis, name: str, config: CircuitBreakerConfig | None = None) -> None:
        self._redis = redis
        self._name = name
        self._config = config or CircuitBreakerConfig()

    @property
    def _failures_key(self) -> str:
        return f"cb:{self._name}:failures"

    @property
    def _open_key(self) -> str:
        return f"cb:{self._name}:open"

    async def ensure_closed(self) -> None:
        """Бросает ошибку, если предохранитель разомкнут."""
        try:
            is_open = await self._redis.get(self._open_key)
        except Exception:  # noqa: BLE001 - Redis недоступен, не блокируем работу
            return
        if is_open:
            ttl = await self._redis.ttl(self._open_key)
            raise ExternalServiceError(
                f"Сервис {self._name} временно недоступен",
                details={"retry_after": max(ttl, 1)},
            )

    async def record_success(self) -> None:
        try:
            await self._redis.delete(self._failures_key)
        except Exception:  # noqa: BLE001
            return

    async def record_failure(self) -> None:
        """Увеличивает счётчик отказов и размыкает цепь при достижении порога."""
        try:
            pipe = self._redis.pipeline()
            pipe.incr(self._failures_key)
            pipe.expire(self._failures_key, self._config.window_seconds)
            failures, _ = await pipe.execute()
            if int(failures) >= self._config.failure_threshold:
                await self._redis.setex(self._open_key, self._config.cooldown_seconds, "1")
                log.error(
                    "circuit_breaker_opened",
                    service=self._name,
                    cooldown=self._config.cooldown_seconds,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("circuit_breaker_unavailable", error=str(exc))
