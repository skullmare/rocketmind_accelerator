"""Шина событий запуска: persist + Redis pub/sub.

Схема доставки:

    воркер ──publish──▶ [БД: run_events] ──▶ [Redis PUBLISH run:{id}]
                                                    │
    браузер ◀──SSE── API-инстанс ◀──SUBSCRIBE───────┘

Инвариант доставки — «что ушло в Redis, то уже читается из БД»: событие
коммитится до рассылки. Читатель зеркально соблюдает порядок: сначала
подписка, потом догон из БД. Вместе это не оставляет окна для потери:

  * опубликовано до подписки → уже закоммичено → придёт догоном;
  * опубликовано после подписки → придёт живым потоком;
  * пересечение снимается по `seq`.

Нарушение любой из двух половин возвращает потери, причём незаметные:
теряются самые ранние события хода, когда подписчик ещё не подключился.

Почему так, а не «просто in-memory очередь»:
  * запуск выполняется в arq-воркере, а SSE держит API-инстанс — нужен транспорт
    между процессами;
  * запись в БД делает поток воспроизводимым: при переподключении клиент
    присылает `Last-Event-ID`, и мы догоняем пропущенное из таблицы;
  * порядок гарантируется монотонным `seq`, который выдаёт сама БД.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.client import PubSub
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.events.types import EventType, RunEventModel, sanitize_payload
from app.core.logging import get_logger
from app.db.models import Run, RunEvent

log = get_logger(__name__)

CHANNEL_PREFIX = "run-events"


def channel_for(run_id: UUID | str) -> str:
    return f"{CHANNEL_PREFIX}:{run_id}"


class EventBus:
    """Публикация и подписка на события запуска."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def publish(
        self,
        session: AsyncSession,
        *,
        run_id: UUID,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
        step_key: str | None = None,
        agent_key: str | None = None,
    ) -> RunEventModel:
        """Сохраняет событие и рассылает его подписчикам.

        Санитизация payload выполняется здесь — это единственный путь наружу.

        Порядок «сначала БД, потом Redis» обязателен, и коммит здесь не
        избыточен. Именно он даёт инвариант доставки: **что ушло в Redis, то
        уже читается из БД**. Вместе с подпиской до выборки (см. маршрут
        `/runs/{id}/stream`) он закрывает поток от потерь: событие, ушедшее в
        Redis до подписки, к моменту выборки уже в БД и придёт догоном, а
        всё остальное придёт живым потоком. Пересечение снимается по `seq`.

        Без коммита инвариант ломался: ход идёт в одной транзакции, `flush`
        виден только внутри неё, и для другого соединения таблица событий во
        время хода пуста. Догон возвращал ноль строк, поток жил на одном
        pub/sub, и всё опубликованное до подписки пропадало. На практике
        терялись первые два события — `run_started` и `message_started`, —
        а без `message_started` интерфейс не знает `message_id`: пузырь
        ответа не создаётся, пайплайну некуда рисоваться, и ответ виден
        только после перезагрузки страницы.
        """
        clean_payload = sanitize_payload(event_type, payload or {})
        seq = await self._next_seq(session, run_id)
        created_at = datetime.now(UTC)

        session.add(
            RunEvent(
                run_id=run_id,
                seq=seq,
                event_type=event_type.value,
                step_key=step_key,
                agent_key=agent_key,
                payload=clean_payload,
                created_at=created_at,
            )
        )
        # Не `flush`: до коммита строка не видна соединению, которое держит
        # SSE, — а рассылка в Redis идёт следом. `expire_on_commit=False`,
        # поэтому объекты хода после коммита остаются пригодными к работе.
        await session.commit()

        event = RunEventModel(
            seq=seq,
            type=event_type,
            run_id=str(run_id),
            step_key=step_key,
            agent_key=agent_key,
            payload=clean_payload,
            ts=created_at,
        )
        await self._fanout(run_id, event)
        return event

    async def _next_seq(self, session: AsyncSession, run_id: UUID) -> int:
        """Атомарно увеличивает счётчик событий запуска.

        `UPDATE ... RETURNING` блокирует строку запуска на время инкремента,
        поэтому параллельные шаги не могут получить одинаковый seq.
        """
        result = await session.execute(
            update(Run)
            .where(Run.id == run_id)
            .values(last_event_seq=Run.last_event_seq + 1)
            .returning(Run.last_event_seq)
        )
        seq = result.scalar_one_or_none()
        if seq is None:
            raise ValueError(f"Запуск {run_id} не найден")
        return int(seq)

    async def _fanout(self, run_id: UUID, event: RunEventModel) -> None:
        """Рассылает событие в Redis. Сбой рассылки не должен ронять запуск."""
        try:
            await self._redis.publish(
                channel_for(run_id), json.dumps(event.to_sse_data(), ensure_ascii=False)
            )
        except Exception as exc:  # noqa: BLE001
            # Событие уже в БД — клиент получит его при переподключении.
            log.warning("event_fanout_failed", run_id=str(run_id), error=str(exc))

    async def replay(
        self, session: AsyncSession, run_id: UUID, *, after_seq: int = 0, limit: int = 1000
    ) -> list[RunEventModel]:
        """Возвращает уже случившиеся события — для догона после переподключения."""
        rows = await session.execute(
            select(RunEvent)
            .where(RunEvent.run_id == run_id, RunEvent.seq > after_seq)
            .order_by(RunEvent.seq)
            .limit(limit)
        )
        return [
            RunEventModel(
                seq=row.seq,
                type=EventType(row.event_type),
                run_id=str(row.run_id),
                step_key=row.step_key,
                agent_key=row.agent_key,
                payload=row.payload,
                ts=row.created_at,
            )
            for row in rows.scalars()
        ]

    async def open_subscription(self, run_id: UUID) -> EventSubscription:
        """Открывает подписку на события запуска.

        Подписка открывается отдельным вызовом, а не при первом чтении:
        подписаться нужно **до** того, как читатель догонит пропущенное из
        БД, иначе всё опубликованное за время догона потеряется — в выборку
        оно уже не попало, а подписки ещё не было.
        """
        channel = channel_for(run_id)
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(channel)
        return EventSubscription(pubsub, channel)


class EventSubscription:
    """Открытая подписка на канал запуска.

    Между открытием и первым чтением сообщения не теряются: они копятся на
    соединении с Redis, поэтому читать можно начать позже — этим и пользуется
    SSE-поток, чтобы сначала отдать историю из БД.
    """

    def __init__(self, pubsub: PubSub, channel: str) -> None:
        self._pubsub = pubsub
        self._channel = channel

    async def __aiter__(self) -> AsyncIterator[RunEventModel]:
        async for message in self._pubsub.listen():
            if message.get("type") != "message":
                continue
            try:
                data = json.loads(message["data"])
                yield RunEventModel(
                    seq=data["seq"],
                    type=EventType(data["type"]),
                    run_id=data["run_id"],
                    step_key=data.get("step_key"),
                    agent_key=data.get("agent_key"),
                    payload=data.get("payload", {}),
                    ts=datetime.fromisoformat(data["ts"]),
                )
            except (ValueError, KeyError) as exc:
                log.warning("event_decode_failed", error=str(exc))

    async def aclose(self) -> None:
        await self._pubsub.unsubscribe(self._channel)
        await self._pubsub.aclose()
