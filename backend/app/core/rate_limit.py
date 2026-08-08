"""Rate limiting на Redis (sliding window через фиксированные окна с TTL).

Собственная реализация выбрана осознанно: нужен лимит по составному ключу
(пользователь + компания + маршрут) и мягкая деградация при недоступности Redis.
Готовые библиотеки (slowapi) завязаны на IP и на синхронный стек.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from app.core.errors import RateLimited
from app.core.logging import get_logger
from app.core.redis import get_redis

log = get_logger(__name__)

_UNITS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
_RULE_RE = re.compile(r"^(\d+)\s*/\s*(second|minute|hour|day)$")


@dataclass(frozen=True, slots=True)
class RateLimitRule:
    """Правило вида «N запросов за период»."""

    limit: int
    window_seconds: int

    @classmethod
    def parse(cls, expression: str) -> RateLimitRule:
        match = _RULE_RE.match(expression.strip())
        if not match:
            raise ValueError(f"Некорректное правило rate limit: {expression!r}")
        return cls(limit=int(match.group(1)), window_seconds=_UNITS[match.group(2)])


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after: int


class RateLimiter:
    """Счётчик запросов в Redis с окном фиксированной длины."""

    def __init__(self, *, enabled: bool = True) -> None:
        self._enabled = enabled

    async def check(self, key: str, rule: RateLimitRule) -> RateLimitResult:
        """Инкрементирует счётчик и сообщает, разрешён ли запрос."""
        if not self._enabled:
            return RateLimitResult(allowed=True, remaining=rule.limit, retry_after=0)

        window = int(time.time()) // rule.window_seconds
        redis_key = f"rl:{key}:{window}"
        try:
            redis = get_redis()
            pipe = redis.pipeline()
            pipe.incr(redis_key)
            pipe.expire(redis_key, rule.window_seconds + 1)
            used, _ = await pipe.execute()
        except Exception as exc:  # noqa: BLE001 - Redis недоступен
            # Мягкая деградация: недоступность Redis не должна ронять API.
            log.warning("rate_limit_unavailable", error=str(exc))
            return RateLimitResult(allowed=True, remaining=rule.limit, retry_after=0)

        used = int(used)
        if used > rule.limit:
            retry_after = rule.window_seconds - (int(time.time()) % rule.window_seconds)
            return RateLimitResult(allowed=False, remaining=0, retry_after=retry_after)
        return RateLimitResult(allowed=True, remaining=max(rule.limit - used, 0), retry_after=0)

    async def enforce(self, key: str, expression: str) -> None:
        """Проверяет лимит и бросает `RateLimited`, если он превышен."""
        result = await self.check(key, RateLimitRule.parse(expression))
        if not result.allowed:
            raise RateLimited(
                "Слишком много запросов, попробуйте позже",
                details={"retry_after": result.retry_after},
            )
