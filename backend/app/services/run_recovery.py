"""Восстановление после потерянных ходов.

Ход выполняется в отдельном процессе, и этот процесс может исчезнуть:
перезапуск контейнера, нехватка памяти, потерянная задача очереди, обрыв
соединения с Redis. Запись хода при этом остаётся в статусе «в работе»
навсегда, и последствия видит пользователь:

  * в чате вечно горит «Alex думает», а кнопка «Остановить» ничего не находит;
  * проект заблокирован — новое сообщение отклоняется как «Alex уже работает».

Признак «ходом кто-то занят» даёт `RunHeartbeat`. Всё, что осталось без него
дольше отсрочки, считается потерянным и закрывается здесь: статус хода,
сообщение ассистента и событие в поток — чтобы интерфейс немедленно ожил.

Уборка запускается из двух мест:
  * периодически в воркере (регулярная зачистка);
  * по требованию — перед открытием проекта и перед отправкой сообщения,
    чтобы пользователь не ждал следующего цикла уборки.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.events.bus import EventBus
from app.ai.events.types import EventType
from app.ai.orchestration.liveness import RunHeartbeat
from app.core.logging import get_logger
from app.db.models import Message, MessageStatus, Run, RunStatus
from app.db.models.enums import TERMINAL_RUN_STATUSES
from app.workers.queue import turn_is_waiting_for_worker

log = get_logger(__name__)

#: Сколько ход может прожить без признака жизни, прежде чем считаться потерянным.
#: Больше, чем TTL признака жизни: задача могла ещё не дойти до воркера.
DEFAULT_GRACE_SECONDS = 180

LOST_RUN_MESSAGE = (
    "Работа была прервана: обработка запроса неожиданно остановилась. "
    "Отправьте сообщение ещё раз — я продолжу с того же места."
)


class RunRecoveryService:
    """Закрывает ходы, которыми больше никто не занимается."""

    def __init__(
        self,
        session: AsyncSession,
        redis: Redis,
        *,
        bus: EventBus | None = None,
        grace_seconds: int = DEFAULT_GRACE_SECONDS,
    ) -> None:
        self._session = session
        self._redis = redis
        self._bus = bus or EventBus(redis)
        self._grace = timedelta(seconds=grace_seconds)

    async def recover_project(self, project_id: UUID) -> int:
        """Закрывает потерянные ходы одного проекта."""
        rows = await self._session.execute(
            select(Run).where(
                Run.project_id == project_id,
                Run.status.notin_(list(TERMINAL_RUN_STATUSES)),
            )
        )
        return await self._recover_all(list(rows.scalars()))

    async def sweep(self, *, limit: int = 200) -> int:
        """Периодическая уборка по всей платформе."""
        rows = await self._session.execute(
            select(Run)
            .where(
                Run.status.notin_(list(TERMINAL_RUN_STATUSES)),
                Run.created_at < datetime.now(UTC) - self._grace,
            )
            .order_by(Run.created_at)
            .limit(limit)
        )
        return await self._recover_all(list(rows.scalars()))

    async def _recover_all(self, runs: list[Run]) -> int:
        recovered = 0
        for run in runs:
            if await self.recover_run(run):
                recovered += 1
        return recovered

    async def recover_run(self, run: Run) -> bool:
        """Закрывает один ход, если он действительно потерян.

        Возвращает True, если ход был закрыт. Признаков жизни два, и каждый
        отвечает за свою фазу:

        * ход уже выполняется — за него отвечает `RunHeartbeat`, который
          воркер продлевает каждые пару секунд;
        * ход ещё не начинался — он может просто ждать свободного воркера.
          Под нагрузкой это ожидание легко превышает отсрочку, и без такой
          проверки уборка закрывала бы сообщения, которые даже не начинали
          выполняться.

        Проверка очереди применяется только к неначатым ходам. Для начатого
        она навредила бы: запись задачи в очереди переживает смерть воркера, и
        ход, за который уже никто не отвечает, считался бы живым часами.
        """
        if run.status in TERMINAL_RUN_STATUSES:
            return False
        if datetime.now(UTC) - self._started_or_created(run) < self._grace:
            return False
        if await RunHeartbeat(self._redis, run.id).is_alive():
            return False
        if run.status == RunStatus.queued and await turn_is_waiting_for_worker(self._redis, run.id):
            return False

        log.warning("run_recovered", run_id=str(run.id), status=run.status)

        run.status = RunStatus.timed_out
        run.error_message = "Обработка прервана: исполнитель хода не отвечает"
        run.finished_at = datetime.now(UTC)
        await self._close_messages(run)
        await self._session.flush()

        # Событие публикуется после записи статуса: подписчик, получивший его,
        # обязан увидеть уже закрытый ход, а не гонку двух источников правды.
        await self._bus.publish(
            self._session,
            run_id=run.id,
            event_type=EventType.run_failed,
            payload={
                "run_id": str(run.id),
                "reason": "Обработка прервана: исполнитель хода не отвечает",
                "stage": "lost",
            },
        )
        return True

    async def _close_messages(self, run: Run) -> None:
        """Доводит до терминального состояния незаконченные сообщения хода."""
        rows = await self._session.execute(
            select(Message).where(
                Message.run_id == run.id, Message.status == MessageStatus.streaming
            )
        )
        for message in rows.scalars():
            message.status = MessageStatus.failed
            if not message.content:
                message.content = LOST_RUN_MESSAGE

    @staticmethod
    def _started_or_created(run: Run) -> datetime:
        moment = run.started_at or run.created_at
        return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
