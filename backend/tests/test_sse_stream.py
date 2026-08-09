"""Тесты SSE-потока событий хода.

Каждый тест закрывает конкретный сбой из журнала эксплуатации.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.ai.events.bus import EventBus
from app.ai.events.types import EventType
from app.api.v1.routes.runs import stream_run
from app.db.models.enums import RunStatus


class _BusStub:
    """Шина, которая запоминает порядок обращений.

    Больше от неё ничего не нужно: проверяется именно последовательность.
    """

    def __init__(self, *, replay_fails: bool = False) -> None:
        self.calls: list[str] = []
        self.subscription = _SubscriptionStub()
        self._replay_fails = replay_fails

    async def open_subscription(self, run_id: uuid.UUID) -> _SubscriptionStub:
        self.calls.append("open_subscription")
        return self.subscription

    async def replay(self, session: Any, run_id: uuid.UUID, *, after_seq: int = 0) -> list[Any]:
        self.calls.append("replay")
        if self._replay_fails:
            raise RuntimeError("БД недоступна")
        return []


class _SubscriptionStub:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class _RunStub:
    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self.status = RunStatus.running


class _SettingsStub:
    sse_heartbeat_seconds = 15
    sse_max_connection_seconds = 3600


async def test_subscription_opens_before_replay() -> None:
    """Подписка устанавливается до выборки из БД.

    Регрессия production: подписывались после того, как история из БД уже
    ушла в сокет. Всё, что воркер публиковал в этом окне, пропадало —
    в выборку не попало, слушателя ещё не было. Для только что запущенного
    хода туда укладывались и первые шаги, и `run_finished`: плашка «думает»
    гасла, а ответ пользователь видел только после перезагрузки страницы.
    """
    bus = _BusStub()

    await stream_run(
        request=None,  # type: ignore[arg-type]
        context=(_RunStub(), None),  # type: ignore[arg-type]
        session=None,  # type: ignore[arg-type]
        bus=bus,  # type: ignore[arg-type]
        settings=_SettingsStub(),  # type: ignore[arg-type]
        last_event_id=None,
        after_seq=0,
    )

    assert bus.calls == ["open_subscription", "replay"]


async def test_subscription_is_closed_when_replay_fails() -> None:
    """Упавшая выборка не оставляет висеть подписку на Redis."""
    bus = _BusStub(replay_fails=True)

    with pytest.raises(RuntimeError):
        await stream_run(
            request=None,  # type: ignore[arg-type]
            context=(_RunStub(), None),  # type: ignore[arg-type]
            session=None,  # type: ignore[arg-type]
            bus=bus,  # type: ignore[arg-type]
            settings=_SettingsStub(),  # type: ignore[arg-type]
            last_event_id=None,
            after_seq=0,
        )

    assert bus.subscription.closed is True


# --- Инвариант доставки -----------------------------------------------------


class _OrderedSessionStub:
    """Сессия, которая записывает порядок обращений к ней."""

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def execute(self, statement: Any) -> _ResultStub:
        return _ResultStub()

    def add(self, instance: Any) -> None:
        self.calls.append("add")

    async def flush(self) -> None:
        self.calls.append("flush")

    async def commit(self) -> None:
        self.calls.append("commit")


class _ResultStub:
    def scalar_one_or_none(self) -> int:
        return 1


class _RedisStub:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def publish(self, channel: str, data: str) -> None:
        self.calls.append("fanout")


async def test_event_reaches_database_before_redis() -> None:
    """Событие коммитится до рассылки в Redis.

    Регрессия production: ход идёт в одной транзакции, а `flush` виден только
    внутри неё — для соединения, держащего SSE, таблица событий во время хода
    была пуста. Догон возвращал ноль строк, поток жил на одном pub/sub, и всё
    опубликованное до подписки пропадало. Так терялись `run_started` и
    `message_started`: без `message_id` из второго интерфейс не создавал пузырь
    ответа, и ответ появлялся только после перезагрузки страницы.
    """
    calls: list[str] = []
    bus = EventBus(_RedisStub(calls))  # type: ignore[arg-type]

    await bus.publish(
        _OrderedSessionStub(calls),  # type: ignore[arg-type]
        run_id=uuid.uuid4(),
        event_type=EventType.run_started,
        payload={"run_id": str(uuid.uuid4())},
    )

    assert "flush" not in calls, "flush недостаточно: другая сессия строку не увидит"
    assert calls.index("commit") < calls.index("fanout")
