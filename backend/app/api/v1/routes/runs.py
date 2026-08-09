"""Маршруты ходов Alex: состояние, отмена и SSE-поток событий.

Архитектура потока
------------------
    браузер ──GET /runs/{id}/stream──▶ API
                                        │ 1. replay из БД (события > last_event_id)
                                        │ 2. SUBSCRIBE Redis run-events:{id}
                                        │ 3. heartbeat каждые N секунд
                                        ▼
                              поток text/event-stream

Почему так:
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
from sqlalchemy import select

from app.ai.events.types import EventType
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
from app.db.models import RunStep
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
    request: Request, context: RunRead, redis: RedisDep, audit: AuditDep
) -> OkResponse:
    """Останавливает ход.

    Флаг ставится в Redis: воркер видит его между итерациями и корректно
    завершает работу, сохраняя уже полученные результаты.
    """
    from app.ai.orchestration.engine import CancellationToken

    run, access = context
    if run.status in TERMINAL_RUN_STATUSES:
        return OkResponse(message="Ход уже завершён")

    await CancellationToken(redis, run.id).request()
    run.cancel_requested_at = datetime.now(UTC)

    await audit.record(
        AuditAction.run_cancelled,
        actor_user_id=access.user.id,
        company_id=run.company_id,
        target_type="run",
        target_id=run.id,
        ip_address=client_ip(request),
    )
    return OkResponse(message="Остановка запрошена")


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

    # Догон пропущенного читается здесь, а не внутри генератора: сессия БД —
    # зависимость запроса, и её закрывают до того, как тело ответа начнёт
    # отдаваться. Обращение к ней из генератора оставляло соединение
    # незакрытым до сборки мусора.
    replayed = await bus.replay(session, run_id, after_seq=start_from)
    run_finished = run.status in TERMINAL_RUN_STATUSES

    async def event_source() -> AsyncIterator[str]:
        yield _format_sse("connected", {"run_id": str(run_id), "from_seq": start_from}, None)

        # 1. Догоняем пропущенное.
        last_seq = start_from
        for event in replayed:
            last_seq = event.seq
            yield _format_sse(event.type.value, event.to_sse_data(), event.seq)

        # Ход уже завершён — незачем держать соединение.
        if run_finished and replayed:
            yield _format_sse("stream_closed", {"reason": "run_finished"}, None)
            return

        # 2. Слушаем новые события с периодическим heartbeat.
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        consumer = asyncio.create_task(_pump(bus, run_id, last_seq, queue))
        started = datetime.now(UTC)

        try:
            while True:
                if await request.is_disconnected():
                    break
                if (
                    datetime.now(UTC) - started
                ).total_seconds() > settings.sse_max_connection_seconds:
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

                yield chunk
                if _is_terminal_chunk(chunk):
                    yield _format_sse("stream_closed", {"reason": "run_finished"}, None)
                    break
        finally:
            consumer.cancel()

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


async def _pump(bus, run_id, last_seq: int, queue: asyncio.Queue[str]) -> None:
    """Перекладывает события из Redis в очередь генератора."""
    try:
        async for event in bus.subscribe(run_id):
            if event.seq <= last_seq:
                continue  # уже отдано во время replay
            await queue.put(_format_sse(event.type.value, event.to_sse_data(), event.seq))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("sse_pump_failed", run_id=str(run_id), error=str(exc))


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
