"""Восстановление после потерянных ходов.

Ход выполняется в отдельном процессе, и этот процесс может исчезнуть:
перезапуск контейнера, нехватка памяти, потерянная задача очереди, обрыв
соединения с Redis. Запись хода при этом остаётся в статусе «в работе»
навсегда, и последствия видит пользователь:

  * в чате вечно горит «Alex думает», а кнопка «Остановить» ничего не находит;
  * проект заблокирован — новое сообщение отклоняется как «Alex уже работает».

Занят ли ходом кто-нибудь, показывают два признака: отметка работающего
воркера (`RunHeartbeat`) и задача в очереди для хода, который ещё не
начинался. Всё, что осталось без обоих дольше отсрочки, считается потерянным
и закрывается здесь: статус хода, сообщение ассистента и событие в поток —
чтобы интерфейс немедленно ожил.

Уборка запускается из четырёх мест:
  * периодически в воркере (регулярная зачистка);
  * при открытии проекта и при отправке сообщения — чтобы пользователь не
    ждал следующего цикла уборки и не упирался в заблокированный проект;
  * по кнопке «Остановить», когда останавливать уже нечего.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.events.bus import EventBus
from app.ai.events.types import EventType
from app.ai.orchestration.liveness import RunHeartbeat
from app.core.logging import get_logger
from app.db.models import Message, MessageStatus, Run, RunStatus
from app.db.models.enums import TERMINAL_RUN_STATUSES
from app.db.session import execute_update
from app.workers.queue import turn_is_waiting_for_worker

log = get_logger(__name__)

#: Сколько ход может прожить без признака жизни, прежде чем считаться потерянным.
#: Больше, чем TTL признака жизни: задача могла ещё не дойти до воркера.
DEFAULT_GRACE_SECONDS = 180

LOST_RUN_REASON = "Обработка прервана: исполнитель хода не отвечает"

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

        previous_status = run.status
        if not await self._claim(run):
            # Ход достался кому-то другому между проверкой и записью: воркер
            # как раз взял его в работу или закрыл. Спорить не о чем.
            log.info("run_recovery_lost_race", run_id=str(run.id))
            return False

        log.warning("run_recovered", run_id=str(run.id), status=previous_status)
        await self._close_messages(run)
        await self._session.flush()

        # Событие публикуется после записи статуса: подписчик, получивший его,
        # обязан увидеть уже закрытый ход, а не гонку двух источников правды.
        await self._bus.publish(
            self._session,
            run_id=run.id,
            event_type=EventType.run_failed,
            payload={"run_id": str(run.id), "reason": LOST_RUN_REASON, "stage": "lost"},
        )
        return True

    async def _claim(self, run: Run) -> bool:
        """Переводит ход в терминальный статус, если его никто не перехватил.

        Условие на статус в самом UPDATE — не перестраховка. Уборщик и воркер
        работают в разных транзакциях и решают одно и то же: воркер начинает
        ход, а уборщик его хоронит. Без сверки статуса при записи уборщик мог
        бы закрыть ход, который в этот самый момент начал выполняться, — и
        пользователь увидел бы «прервано» у работающей задачи, за которую
        продолжает списываться бюджет.
        """
        changed = await execute_update(
            self._session,
            update(Run)
            .where(Run.id == run.id, Run.status == run.status)
            .values(
                status=RunStatus.timed_out,
                error_message=LOST_RUN_REASON,
                finished_at=datetime.now(UTC),
            ),
        )
        if changed != 1:
            return False

        # Объект в сессии приводится к тому, что записано: дальше по нему
        # принимаются решения (и в вызывающем коде тоже).
        run.status = RunStatus.timed_out
        run.error_message = LOST_RUN_REASON
        run.finished_at = datetime.now(UTC)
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
