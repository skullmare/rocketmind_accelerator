"""Асинхронный движок, фабрика сессий SQLAlchemy и защита сессии от гонок."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TypeVar

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

T = TypeVar("T")

#: Сколько ждём завершения уже начатой операции при отмене хода.
DRAIN_TIMEOUT_SECONDS = 10.0
#: Сколько ждём, пока снятая операция свернётся.
CANCEL_TIMEOUT_SECONDS = 2.0


def init_engine(settings: Settings) -> AsyncEngine:
    """Создаёт движок один раз на процесс."""
    global _engine, _session_factory
    if _engine is None:
        _engine = create_async_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,
            pool_recycle=1800,
            echo=False,
        )
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False, class_=AsyncSession)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        raise RuntimeError("БД не инициализирована: вызови init_engine() при старте")
    return _session_factory


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Сессия с автоматическим commit/rollback — для фоновых задач и воркеров."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


class SessionGuard:
    """Единственная точка доступа к сессии хода из параллельных задач.

    `AsyncSession` держит одно соединение и **не рассчитана на одновременное
    использование**: два корутины, вошедшие в неё вместе, получают
    `IllegalStateChangeError` (SQLAlchemy) или «another operation is in
    progress» (asyncpg), после чего сессия непригодна до отката. В ходе Alex
    параллельность — норма: несколько делегирований работают одновременно,
    и каждое пишет шаг и публикует события.

    Поэтому все обращения к сессии хода проходят через `run()`:

      * блокировка сериализует операции — гонки становятся невозможны;
      * `shield` не даёт отмене хода оборвать запись на полпути и оставить
        сессию в состоянии, из которого её уже не восстановить.

    Операции здесь короткие (`flush`, `commit`, точечный `select`), поэтому
    сериализация не становится узким местом: время хода определяют вызовы
    моделей, а не запись событий.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._lock = asyncio.Lock()

    @property
    def session(self) -> AsyncSession:
        """Сессия напрямую — только для заведомо последовательных участков."""
        return self._session

    async def run(self, operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
        """Выполняет операцию с сессией под блокировкой и без прерывания.

        При отмене хода блокировка удерживается, пока начатая операция не
        закончится. Иначе `shield` дал бы худший из миров: ожидающий отпустил
        бы блокировку, а сама операция продолжила бы работать в сессии — ровно
        та гонка, ради предотвращения которой guard и существует.
        """
        async with self._lock:
            task = asyncio.ensure_future(operation(self._session))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                await self._drain(task)
                raise

    @staticmethod
    async def _drain(task: asyncio.Task[T]) -> None:
        """Доводит начатую операцию до конца, прежде чем отпустить блокировку.

        Если она не заканчивается за отведённое время, её снимают: сессия
        после этого непригодна, но освобождённая блокировка хотя бы не
        пустит в неё следующего писателя (финал хода в таком случае пишется
        через отдельную сессию — см. `TurnRunner`).
        """
        _, pending = await asyncio.wait({task}, timeout=DRAIN_TIMEOUT_SECONDS)
        if pending:
            task.cancel()
            await asyncio.wait({task}, timeout=CANCEL_TIMEOUT_SECONDS)
            return
        # Исключение прерванной операции забираем, чтобы оно не всплыло
        # предупреждением «exception was never retrieved».
        if not task.cancelled() and (error := task.exception()) is not None:
            log.warning("guarded_operation_failed", error=str(error))

    async def flush(self) -> None:
        await self.run(lambda session: session.flush())

    async def commit(self) -> None:
        await self.run(lambda session: session.commit())


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
