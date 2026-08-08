"""Очередь фоновых задач на arq.

arq выбран вместо Celery: он нативно асинхронный (как и весь backend),
использует уже имеющийся Redis и не тянет отдельный брокер и конфигурацию.
Для нашего профиля нагрузки — длинные I/O-bound задачи — этого достаточно.
"""

from __future__ import annotations

from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)

TURN_TASK = "process_turn"
INGEST_TASK = "ingest_document"

_pool: ArqRedis | None = None


def redis_settings(settings: Settings) -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)


async def init_queue(settings: Settings) -> ArqRedis:
    """Создаёт пул подключения к очереди (один на процесс)."""
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings(settings))
    return _pool


def get_queue() -> ArqRedis:
    if _pool is None:
        raise RuntimeError("Очередь не инициализирована")
    return _pool


async def close_queue() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None


async def enqueue_turn(run_id: UUID) -> None:
    """Ставит ход Alex в очередь на выполнение.

    `_job_id` делает постановку идемпотентной: повторный вызов для того же
    хода не создаст второй задачи.
    """
    await get_queue().enqueue_job(TURN_TASK, str(run_id), _job_id=f"turn:{run_id}")
    log.info("turn_enqueued", run_id=str(run_id))


async def enqueue_document_ingestion(document_id: UUID) -> None:
    """Ставит документ в очередь на индексацию."""
    await get_queue().enqueue_job(INGEST_TASK, str(document_id), _job_id=f"ingest:{document_id}")
    log.info("ingestion_enqueued", document_id=str(document_id))
