"""Очередь фоновых задач на arq.

arq выбран вместо Celery: он нативно асинхронный (как и весь backend),
использует уже имеющийся Redis и не тянет отдельный брокер и конфигурацию.
Для нашего профиля нагрузки — длинные I/O-bound задачи — этого достаточно.
"""

from __future__ import annotations

from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.constants import default_queue_name, in_progress_key_prefix
from redis.asyncio import Redis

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


def turn_job_id(run_id: UUID) -> str:
    return f"turn:{run_id}"


async def enqueue_turn(run_id: UUID) -> None:
    """Ставит ход Alex в очередь на выполнение.

    `_job_id` делает постановку идемпотентной: повторный вызов для того же
    хода не создаст второй задачи.
    """
    await get_queue().enqueue_job(TURN_TASK, str(run_id), _job_id=turn_job_id(run_id))
    log.info("turn_enqueued", run_id=str(run_id))


async def turn_is_waiting_for_worker(redis: Redis, run_id: UUID) -> bool:
    """Стоит ли ход в очереди, не взятый пока ни одним воркером.

    Нужно тому, кто решает, не потерян ли ход. Пока задача ждёт свободного
    воркера, признака жизни у неё ещё нет, но ход совершенно точно жив: под
    нагрузкой ожидание легко превышает отсрочку уборки, и без этой проверки
    сообщения пользователей закрывались бы, так и не начав выполняться.

    Ожидание подтверждает любой из двух следов задачи в Redis:

    * **запись в очереди** держится, пока задача не выполнена, и переживает
      перезапуск воркера: ход, за которым она стоит, дождётся исполнителя;
    * **замок «выполняется»** воркер ставит в тот момент, когда забирает
      задачу, — на мгновение раньше, чем сама задача успевает отметиться
      живой. Это мгновение и есть причина учитывать замок: без него ход,
      только что взятый в работу, выглядел бы потерянным, и уборка закрыла бы
      сообщение пользователя ровно в момент начала работы над ним.

    Спрашивать об этом имеет смысл только про ход, который ещё не начинался.
    У начатого следы задачи те же, но там они означали бы «жив» ещё часами
    после смерти исполнителя, поэтому за начатый ход отвечает исключительно
    `RunHeartbeat` — воркер продлевает его каждые пару секунд.

    Недоступность Redis трактуется как «ждёт»: закрыть ход, который вот-вот
    начнёт выполняться, хуже, чем подождать следующей уборки.
    """
    job_id = turn_job_id(run_id)
    try:
        if await redis.exists(f"{in_progress_key_prefix}{job_id}"):
            return True
        return await redis.zscore(default_queue_name, job_id) is not None
    except Exception as exc:  # noqa: BLE001 - решение принимается в пользу хода
        log.warning("turn_job_lookup_failed", run_id=str(run_id), error=str(exc))
        return True


async def enqueue_document_ingestion(document_id: UUID) -> None:
    """Ставит документ в очередь на индексацию."""
    await get_queue().enqueue_job(INGEST_TASK, str(document_id), _job_id=f"ingest:{document_id}")
    log.info("ingestion_enqueued", document_id=str(document_id))
