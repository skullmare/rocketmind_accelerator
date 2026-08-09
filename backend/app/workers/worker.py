"""Фоновый воркер arq.

Здесь выполняются длительные задачи: ходы Alex (минуты работы агентов) и
индексация документов. Веб-процесс остаётся отзывчивым.

Запуск: `arq app.workers.worker.WorkerSettings`
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.ai.providers.factory import create_embedding_provider
from app.core.config import get_settings
from app.core.logging import clear_log_context, configure_logging, get_logger
from app.core.redis import close_redis, init_redis
from app.db.session import dispose_engine, init_engine, session_scope
from app.knowledge.ingestion import DocumentIngestionPipeline
from app.knowledge.vector_store import VectorStore
from app.services.turn_runner import TurnRunner
from app.storage.s3 import S3Storage
from app.workers.queue import redis_settings

log = get_logger(__name__)


async def process_turn(ctx: dict[str, Any], run_id: str) -> None:
    """Выполняет один ход Alex."""
    settings = ctx["settings"]
    try:
        async with session_scope() as session:
            runner = TurnRunner(session, settings, ctx["redis_client"], ctx["storage"])
            await runner.execute(UUID(run_id))
    finally:
        clear_log_context()


async def ingest_document(ctx: dict[str, Any], document_id: str) -> None:
    """Индексирует документ в базу знаний."""
    settings = ctx["settings"]
    embeddings = create_embedding_provider(settings)
    try:
        async with session_scope() as session:
            pipeline = DocumentIngestionPipeline(
                session, ctx["storage"], VectorStore(session, embeddings)
            )
            await pipeline.ingest(UUID(document_id))
    except Exception as exc:  # noqa: BLE001 - статус ошибки уже записан в документе
        log.warning("ingestion_task_failed", document_id=document_id, error=str(exc))
    finally:
        await embeddings.aclose()
        clear_log_context()


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings)
    init_engine(settings)

    ctx["settings"] = settings
    ctx["redis_client"] = init_redis(settings)
    ctx["storage"] = S3Storage(settings)
    log.info("worker_started", env=settings.app_env)


async def shutdown(ctx: dict[str, Any]) -> None:
    await close_redis()
    await dispose_engine()
    log.info("worker_stopped")


class WorkerSettings:
    """Конфигурация arq-воркера."""

    functions = [process_turn, ingest_document]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = redis_settings(get_settings())

    # По умолчанию arq отмечается в Redis раз в час — для проверки состояния
    # контейнера это бесполезно долго: зависший воркер оставался бы «здоровым»
    # почти час. Полминуты стоят одной записи в Redis (см. app/workers/health.py).
    health_check_interval = 30

    #: Ходы длинные, поэтому одновременных задач немного — иначе один воркер
    #: будет держать слишком много открытых соединений с моделью и БД.
    max_jobs = 8
    job_timeout = get_settings().run_timeout_seconds + 120
    #: Повтор задачи опасен для платных операций: ход уже мог потратить бюджет.
    max_tries = 1
    keep_result = 3600
