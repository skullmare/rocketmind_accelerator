"""Единая точка доступа к Redis.

Redis используется для трёх задач: rate limiting, pub/sub рассылки SSE-событий
между воркерами и краткоживущего кэша (OTP-попытки, circuit breaker).
"""

from __future__ import annotations

from redis.asyncio import Redis, from_url

from app.core.config import Settings

_client: Redis | None = None


def init_redis(settings: Settings) -> Redis:
    """Создаёт singleton-клиент Redis на процесс."""
    global _client
    if _client is None:
        _client = from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            health_check_interval=30,
        )
    return _client


def get_redis() -> Redis:
    """Возвращает уже инициализированный клиент."""
    if _client is None:
        raise RuntimeError("Redis не инициализирован: вызови init_redis() при старте")
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
