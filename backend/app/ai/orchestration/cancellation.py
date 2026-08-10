"""Остановка хода: кнопка «Остановить» и предельное время работы.

Кнопка обязана срабатывать всегда — иначе пользователь остаётся один на один
с интерфейсом, который «думает» и не реагирует. Поэтому остановка устроена в
три слоя, и каждый следующий срабатывает, если предыдущего не хватило:

    1. флаг в Redis            — API ставит, воркер видит его за ≤ 2 с;
    2. кооперативная проверка  — ход сам прерывается в ближайшей безопасной
                                 точке (следующий фрагмент ответа, следующий
                                 шаг агента, следующий вызов инструмента);
    3. жёсткая отмена задачи   — если за отведённые секунды ход не остановился
                                 сам, супервизор снимает его принудительно.

Тот же механизм закрывает и предельное время хода: дедлайн — это остановка,
о которой попросил не пользователь, а сама система.

Флаг живёт в Redis, потому что нажатие приходит в API-инстанс, а работа идёт
в воркере: общей памяти у них нет.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Coroutine
from typing import Any, TypeVar
from uuid import UUID

from app.ai.orchestration.liveness import RunHeartbeat
from app.core.logging import get_logger
from app.core.tasks import report_task_failure
from app.db.session import CANCEL_TIMEOUT_SECONDS, DRAIN_TIMEOUT_SECONDS

log = get_logger(__name__)

#: Как часто воркер сверяется с флагом отмены и продлевает признак жизни.
POLL_INTERVAL_SECONDS = 2.0
#: Сколько флаг отмены хранится в Redis, если ход завершился раньше.
CANCEL_TTL_SECONDS = 3600
#: Сколько ждём, пока ход остановится сам, прежде чем снять задачу принудительно.
GRACE_SECONDS = 8.0
#: Сколько после этого даём ему на сворачивание (закрыть шаги, отдать события).
#: Не меньше, чем `SessionGuard` тратит на завершение начатой записи: иначе
#: финал хода писался бы в сессию, из которой снятая задача ещё не вышла.
CLEANUP_SECONDS = DRAIN_TIMEOUT_SECONDS + CANCEL_TIMEOUT_SECONDS + 3.0

T = TypeVar("T")


class TurnCancelled(Exception):
    """Ход остановлен: пользователем или по лимиту времени."""

    #: Причина в терминах пользователя (уходит в событие).
    reason: str
    #: `user` — нажата кнопка; `timeout` — исчерпано время хода.
    kind: str

    def __init__(self, reason: str, *, kind: str = "user") -> None:
        super().__init__(reason)
        self.reason = reason
        self.kind = kind


class CancellationSignal:
    """Флаг остановки хода: ставит API, читает воркер."""

    def __init__(self, redis: Any, run_id: UUID) -> None:
        self._redis = redis
        self._key = f"run:cancel:{run_id}"

    async def request(self, ttl_seconds: int = CANCEL_TTL_SECONDS) -> None:
        await self._redis.setex(self._key, ttl_seconds, "1")

    async def is_requested(self) -> bool:
        try:
            return bool(await self._redis.get(self._key))
        except Exception as exc:  # noqa: BLE001 - недоступность Redis не отменяет ход
            log.warning("cancel_flag_read_failed", error=str(exc))
            return False

    async def clear(self) -> None:
        try:
            await self._redis.delete(self._key)
        except Exception:  # noqa: BLE001
            return


class TurnControl:
    """Наблюдатель за одним ходом: отмена, дедлайн и признак жизни.

    Запускается на время хода как асинхронный контекст. Фоновая задача раз в
    `POLL_INTERVAL_SECONDS` продлевает признак жизни и сверяется с флагом
    отмены, поэтому ход узнаёт о нажатой кнопке за секунды, а не в конце
    текущего этапа.
    """

    def __init__(
        self,
        *,
        signal: CancellationSignal,
        heartbeat: RunHeartbeat,
        timeout_seconds: int,
    ) -> None:
        self._signal = signal
        self._heartbeat = heartbeat
        self._timeout_seconds = timeout_seconds
        self._deadline = time.monotonic() + timeout_seconds
        self._stopped = asyncio.Event()
        self._reason: TurnCancelled | None = None
        self._poller: asyncio.Task[None] | None = None

    async def __aenter__(self) -> TurnControl:
        await self._heartbeat.touch()
        self._poller = asyncio.create_task(self._poll())
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._poller is not None:
            self._poller.cancel()
            self._poller = None
        await self._heartbeat.clear()
        await self._signal.clear()

    # --- Состояние ----------------------------------------------------------

    @property
    def stopped(self) -> bool:
        """Запрошена ли остановка (кнопкой или дедлайном)."""
        if self._stopped.is_set():
            return True
        if time.monotonic() >= self._deadline:
            self._stop(self._timeout_reason())
            return True
        return False

    @property
    def reason(self) -> TurnCancelled | None:
        return self._reason

    def raise_if_stopped(self) -> None:
        """Кооперативная точка остановки: вызывается перед каждым этапом."""
        if self.stopped and self._reason is not None:
            raise self._reason

    async def wait_stopped(self) -> TurnCancelled:
        """Ждёт запроса на остановку. Используется супервизором хода."""
        await self._stopped.wait()
        return self._reason or TurnCancelled("Выполнение остановлено")

    # --- Внутреннее ---------------------------------------------------------

    async def _poll(self) -> None:
        """Продлевает признак жизни и следит за флагом отмены."""
        while not self._stopped.is_set():
            await self._heartbeat.touch()

            if await self._signal.is_requested():
                self._stop(TurnCancelled("Остановлено пользователем", kind="user"))
                return
            if time.monotonic() >= self._deadline:
                self._stop(self._timeout_reason())
                return

            await asyncio.sleep(POLL_INTERVAL_SECONDS)

    def _stop(self, reason: TurnCancelled) -> None:
        if self._stopped.is_set():
            return
        self._reason = reason
        self._stopped.set()
        log.info("turn_stop_requested", kind=reason.kind, reason=reason.reason)

    def _timeout_reason(self) -> TurnCancelled:
        return TurnCancelled(
            f"Ход превысил лимит времени ({self._timeout_seconds} с)", kind="timeout"
        )


async def supervise(coroutine: Coroutine[Any, Any, T], control: TurnControl) -> T:
    """Выполняет ход под наблюдением и гарантирует его остановку.

    Сначала ходу дают остановиться самому: кооперативная остановка сохраняет
    уже полученные результаты и оставляет сессию БД в рабочем состоянии. Если
    за `GRACE_SECONDS` он этого не сделал (завис на вызове модели или в
    инструменте без таймаута), задача снимается принудительно — «Остановить»
    обязано срабатывать всегда, даже когда останавливать нечего.
    """
    task = asyncio.create_task(coroutine)
    stop = asyncio.create_task(control.wait_stopped())
    try:
        done, _ = await asyncio.wait({task, stop}, return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            return task.result()

        reason = stop.result()
        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout=GRACE_SECONDS)
        except TimeoutError:
            log.warning("turn_hard_cancelled", kind=reason.kind)
            task.cancel()
            # Сворачивание тоже ограничено по времени: ход мог зависнуть на
            # том же, на чём зависла его работа, и ждать его вечно означало бы
            # снова не остановиться. Отсрочки хватает, чтобы успела закрыться
            # начатая запись в БД (см. `SessionGuard`) — иначе финал хода
            # писался бы в сессию, которая ещё занята.
            _, pending = await asyncio.wait({task}, timeout=CLEANUP_SECONDS)
            if pending:
                log.warning("turn_cleanup_timed_out")
            report_task_failure(task, "turn_cleanup_failed")
            raise reason from None
    finally:
        stop.cancel()
