"""Маршруты ходов Alex: состояние, отмена и SSE-поток событий.

Архитектура потока
------------------
    браузер ──GET /runs/{id}/stream──▶ API
                                        │ 1. SUBSCRIBE Redis run-events:{id}
                                        │ 2. replay из БД (события > last_event_id)
                                        │ 3. heartbeat каждые N секунд
                                        ▼
                              поток text/event-stream

Почему так:
  * **порядок 1 → 2 обязателен**: подписка раньше выборки. При обратном
    порядке события, опубликованные между выборкой и подпиской, теряются
    безвозвратно — в выборку они не попали, а слушателя ещё не было.
    Пересечение двух источников отсеивается по `seq`;
  * **replay** делает поток устойчивым к обрывам: клиент присылает
    `Last-Event-ID`, и мы досылаем всё, что он пропустил;
  * **Redis pub/sub** соединяет воркер (где идёт работа) и любой API-инстанс
    (где висит соединение);
  * **heartbeat** не даёт прокси закрыть «молчащее» соединение и позволяет
    клиенту заметить обрыв.

Безопасность: поток отдаётся только участнику компании — доступ проверяется
до открытия соединения, а сами события уже прошли санитизацию при публикации.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.events.bus import EventBus, EventSubscription
from app.ai.events.types import EventType
from app.ai.orchestration.cancellation import CancellationSignal
from app.ai.orchestration.liveness import RunHeartbeat
from app.api.deps import (
    AuditDep,
    ConversationServiceDep,
    DBDep,
    EventBusDep,
    RedisDep,
    RunRead,
    SettingsDep,
    client_ip,
)
from app.core.logging import get_logger
from app.db.models import Message, MessageStatus, Run, RunStatus, RunStep
from app.db.models.enums import TERMINAL_RUN_STATUSES
from app.schemas.chat import MessageOut, RunDetailOut, RunEventOut, RunOut, RunStepOut
from app.schemas.common import OkResponse
from app.services.audit_service import AuditAction

log = get_logger(__name__)

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("/{run_id}", response_model=RunDetailOut)
async def get_run(context: RunRead, session: DBDep) -> RunDetailOut:
    """Состояние хода и выполненные делегирования."""
    run, _ = context
    rows = await session.execute(
        select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.position)
    )
    return RunDetailOut(
        run=RunOut.model_validate(run),
        steps=[RunStepOut.model_validate(step) for step in rows.scalars()],
    )


@router.get("/{run_id}/messages", response_model=list[MessageOut])
async def run_messages(context: RunRead, conversations: ConversationServiceDep) -> list[MessageOut]:
    """Сообщения, порождённые этим ходом."""
    run, _ = context
    return [
        MessageOut.model_validate(message)
        for message in await conversations.get_run_messages(run.id)
    ]


@router.get("/{run_id}/events", response_model=list[RunEventOut])
async def run_events(
    context: RunRead, session: DBDep, bus: EventBusDep, after_seq: int = 0
) -> list[RunEventOut]:
    """История событий хода (для восстановления состояния без SSE)."""
    run, _ = context
    events = await bus.replay(session, run.id, after_seq=after_seq)
    return [RunEventOut(**event.to_sse_data()) for event in events]


@router.post("/{run_id}/cancel", response_model=OkResponse)
async def cancel_run(
    request: Request,
    context: RunRead,
    session: DBDep,
    redis: RedisDep,
    audit: AuditDep,
) -> OkResponse:
    """Останавливает ход.

    Обычный путь — флаг в Redis: воркер видит его за пару секунд и корректно
    сворачивает работу, сохраняя уже полученные результаты.

    Но останавливать бывает нечего: ход мог осиротеть — воркер умер, задача
    очереди потерялась. Тогда флаг некому прочитать, и кнопка «Остановить»
    выглядела бы сломанной. Поэтому ход, у которого нет признака жизни,
    закрывается здесь же — пользователь получает результат нажатия сразу.
    """
    run, access = context
    if run.status in TERMINAL_RUN_STATUSES:
        return OkResponse(message="Ход уже завершён")

    await CancellationSignal(redis, run.id).request()
    run.cancel_requested_at = datetime.now(UTC)

    await audit.record(
        AuditAction.run_cancelled,
        actor_user_id=access.user.id,
        company_id=run.company_id,
        target_type="run",
        target_id=run.id,
        ip_address=client_ip(request),
    )

    if not await RunHeartbeat(redis, run.id).is_alive():
        await _close_orphaned_run(session, redis, run)
        return OkResponse(message="Ход остановлен")

    return OkResponse(message="Остановка запрошена")


async def _close_orphaned_run(session: AsyncSession, redis: Redis, run: Run) -> None:
    """Закрывает ход, которым никто не занят, и сообщает об этом в поток."""
    run.status = RunStatus.cancelled
    run.finished_at = datetime.now(UTC)

    rows = await session.execute(
        select(Message).where(Message.run_id == run.id, Message.status == MessageStatus.streaming)
    )
    for message in rows.scalars():
        message.status = MessageStatus.cancelled
        if not message.content:
            message.content = "Выполнение остановлено."
    await session.flush()

    await EventBus(redis).publish(
        session,
        run_id=run.id,
        event_type=EventType.run_cancelled,
        payload={"run_id": str(run.id), "reason": "Остановлено пользователем"},
    )
    log.info("orphaned_run_cancelled", run_id=str(run.id))


@router.get("/{run_id}/stream")
async def stream_run(
    request: Request,
    context: RunRead,
    session: DBDep,
    bus: EventBusDep,
    settings: SettingsDep,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    after_seq: int = 0,
) -> StreamingResponse:
    """SSE-поток событий хода."""
    run, _ = context
    run_id = run.id
    start_from = _resolve_start_seq(last_event_id, after_seq)

    # Подписка открывается до выборки из БД, и порядок здесь принципиален.
    # Наоборот — и всё, что воркер опубликует между выборкой и подпиской,
    # пропадёт: в догон оно уже не попало, а слушателя ещё не было. Окно
    # тянулось до конца отдачи истории в сокет, поэтому в него укладывались
    # и первые шаги хода, и его завершение: интерфейс оставался с погасшей
    # плашкой «думает», а ответ появлялся только после перезагрузки страницы.
    # Пересечение отсеивается по `seq` ниже.
    subscription = await bus.open_subscription(run_id)
    try:
        # Догон пропущенного читается здесь, а не внутри генератора: сессия БД —
        # зависимость запроса, и её закрывают до того, как тело ответа начнёт
        # отдаваться. Обращение к ней из генератора оставляло соединение
        # незакрытым до сборки мусора.
        replayed = await bus.replay(session, run_id, after_seq=start_from)
    except BaseException:
        await subscription.aclose()
        raise
    run_finished = run.status in TERMINAL_RUN_STATUSES

    async def event_source() -> AsyncIterator[str]:
        consumer: asyncio.Task[None] | None = None
        # Учёт для записи в лог при закрытии: без него о судьбе подписки
        # известно только время до заголовков, а оно ничего не говорит.
        opened = datetime.now(UTC)
        sent = 0
        reason = "client_gone"
        try:
            # Статус хода уходит первым кадром: клиент, подключившийся к уже
            # завершённому ходу, обязан узнать об этом даже если догонять
            # нечего — иначе он ждёт события, которого не будет, и держит
            # интерфейс в состоянии «идёт работа».
            yield _format_sse(
                "connected",
                {"run_id": str(run_id), "from_seq": start_from, "status": run.status},
                None,
            )

            # 1. Догоняем пропущенное.
            last_seq = start_from
            for event in replayed:
                last_seq = event.seq
                sent += 1
                yield _format_sse(event.type.value, event.to_sse_data(), event.seq)

            # Ход уже завершён — незачем держать соединение. Проверка не
            # зависит от того, было ли что догонять: при переподключении с
            # актуальным `Last-Event-ID` догон пуст, и соединение висело до
            # предельного времени, ничего не отдавая.
            if run_finished:
                reason = "run_finished"
                yield _format_sse("stream_closed", {"reason": "run_finished"}, None)
                return

            # 2. Слушаем новые события с периодическим heartbeat. Сообщения,
            # пришедшие за время догона, ждут на соединении с Redis и будут
            # прочитаны здесь.
            queue: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
            consumer = asyncio.create_task(_pump(subscription, last_seq, queue))
            started = datetime.now(UTC)

            while True:
                if await request.is_disconnected():
                    reason = "client_disconnected"
                    break
                if (
                    datetime.now(UTC) - started
                ).total_seconds() > settings.sse_max_connection_seconds:
                    reason = "max_duration"
                    yield _format_sse("stream_closed", {"reason": "max_duration"}, None)
                    break

                try:
                    chunk = await asyncio.wait_for(
                        queue.get(), timeout=settings.sse_heartbeat_seconds
                    )
                except TimeoutError:
                    yield _format_sse(
                        EventType.heartbeat.value,
                        {"ts": datetime.now(UTC).isoformat()},
                        None,
                    )
                    continue

                sent += 1
                yield chunk
                if _is_terminal_chunk(chunk):
                    reason = "run_finished"
                    yield _format_sse("stream_closed", {"reason": "run_finished"}, None)
                    break
        except asyncio.CancelledError:
            reason = "cancelled"
            raise
        except Exception as exc:
            reason = f"error:{type(exc).__name__}"
            raise
        finally:
            # Единственная запись о судьбе подписки: сколько прожила, сколько
            # событий отдала и почему закрылась. Обработчик этого не знает —
            # он возвращается на заголовках, задолго до конца потока.
            log.info(
                "sse_stream_closed",
                run_id=str(run_id),
                reason=reason,
                events_sent=sent,
                duration_ms=int((datetime.now(UTC) - opened).total_seconds() * 1000),
            )
            # Подписку закрывает поток, а не хендлер: она открыта до возврата
            # ответа и живёт ровно столько, сколько само тело ответа.
            if consumer is not None:
                consumer.cancel()
            await subscription.aclose()

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            # Отключает буферизацию в nginx — иначе поток «залипает».
            "X-Accel-Buffering": "no",
        },
    )


async def _pump(subscription: EventSubscription, last_seq: int, queue: asyncio.Queue[str]) -> None:
    """Перекладывает события из открытой подписки в очередь генератора."""
    try:
        async for event in subscription:
            if event.seq <= last_seq:
                continue  # уже отдано во время replay
            await queue.put(_format_sse(event.type.value, event.to_sse_data(), event.seq))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("sse_pump_failed", error=str(exc))


def _format_sse(event_name: str, data: dict, seq: int | None) -> str:
    """Формирует кадр SSE. `id` позволяет клиенту продолжить с нужного места."""
    lines = [f"event: {event_name}"]
    if seq is not None:
        lines.append(f"id: {seq}")
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def _is_terminal_chunk(chunk: str) -> bool:
    return any(
        f"event: {name}" in chunk
        for name in (
            EventType.run_finished.value,
            EventType.run_failed.value,
            EventType.run_cancelled.value,
        )
    )


def _resolve_start_seq(last_event_id: str | None, after_seq: int) -> int:
    """Определяет, с какого события начинать поток."""
    if last_event_id and last_event_id.isdigit():
        return int(last_event_id)
    return max(after_seq, 0)
