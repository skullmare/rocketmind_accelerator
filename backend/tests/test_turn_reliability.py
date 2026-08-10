"""Тесты надёжности хода Alex.

Каждый тест закрывает конкретный сценарий, в котором пользователь оставался
с вечной плашкой «Alex думает»:

  * параллельные агенты рвали общую сессию БД, и ход падал без финала;
  * кнопка «Остановить» ставила флаг, который никто не читал;
  * зависший вызов не прерывался ничем;
  * умерший воркер навсегда оставлял ход в статусе «выполняется»;
  * пустой плейсхолдер ответа попадал модели в историю диалога.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from arq.constants import default_queue_name

from app.ai.agents.conversation_memory import recent_messages_query
from app.ai.orchestration.budget import RunBudget
from app.ai.orchestration.cancellation import (
    CancellationSignal,
    TurnCancelled,
    TurnControl,
    supervise,
)
from app.ai.orchestration.engine import ConversationEngine
from app.ai.orchestration.liveness import RunHeartbeat
from app.ai.providers.base import ToolCall
from app.ai.tools.base import BaseTool, ToolContext, ToolResult
from app.core.config import get_settings
from app.db.models import MessageStatus, RunStatus
from app.db.session import SessionGuard
from app.services.run_recovery import RunRecoveryService
from app.workers.queue import turn_is_waiting_for_worker, turn_job_id


class _FakeRedis:
    """Минимальный Redis: только то, что нужно флагу и признаку жизни."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        #: Отсортированные множества — из них состоит очередь arq.
        self.queue: dict[str, dict[str, float]] = {}

    async def setex(self, key: str, _ttl: int, value: str) -> None:
        self.values[key] = value

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)

    async def exists(self, *keys: str) -> int:
        return sum(1 for key in keys if key in self.values)

    async def zscore(self, key: str, member: str) -> float | None:
        return self.queue.get(key, {}).get(member)


# --- Сессия под параллельной нагрузкой --------------------------------------


class _StrictSession:
    """Сессия, которая падает при одновременном обращении.

    Так ведут себя настоящие `AsyncSession` и asyncpg: две корутины на одном
    соединении получают ошибку, после которой сессия непригодна.
    """

    def __init__(self) -> None:
        self.busy = False
        self.operations = 0

    async def write(self) -> None:
        if self.busy:
            raise RuntimeError("another operation is in progress")
        self.busy = True
        await asyncio.sleep(0)  # точка переключения между корутинами
        self.operations += 1
        self.busy = False


async def test_guard_serializes_parallel_writes() -> None:
    """Параллельные делегирования не должны рвать общую сессию хода."""
    session = _StrictSession()
    guard = SessionGuard(session)  # type: ignore[arg-type]

    await asyncio.gather(*(guard.run(lambda s: s.write()) for _ in range(20)))

    assert session.operations == 20


async def test_guard_finishes_write_despite_cancellation() -> None:
    """Отмена хода не должна обрывать запись на полпути."""
    session = _StrictSession()
    guard = SessionGuard(session)  # type: ignore[arg-type]
    started = asyncio.Event()

    async def slow_write(target: Any) -> None:
        started.set()
        await asyncio.sleep(0.05)
        await target.write()

    task = asyncio.create_task(guard.run(slow_write))
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.1)
    assert session.operations == 1


# --- Остановка хода ---------------------------------------------------------


def make_control(redis: _FakeRedis, run_id: uuid.UUID, *, timeout: int = 60) -> TurnControl:
    return TurnControl(
        signal=CancellationSignal(redis, run_id),
        heartbeat=RunHeartbeat(redis, run_id),
        timeout_seconds=timeout,
    )


async def test_cancel_flag_stops_turn() -> None:
    """Нажатая кнопка доходит до воркера и прерывает работу."""
    redis = _FakeRedis()
    run_id = uuid.uuid4()

    async with make_control(redis, run_id) as control:
        assert control.stopped is False
        await CancellationSignal(redis, run_id).request()
        await control.wait_stopped()

        with pytest.raises(TurnCancelled) as error:
            control.raise_if_stopped()
    assert error.value.kind == "user"


async def test_deadline_stops_turn() -> None:
    """Предельное время хода останавливает работу без участия пользователя."""
    redis = _FakeRedis()
    async with make_control(redis, uuid.uuid4(), timeout=0) as control:
        with pytest.raises(TurnCancelled) as error:
            control.raise_if_stopped()
    assert error.value.kind == "timeout"


async def test_control_marks_run_alive() -> None:
    """Пока ход выполняется, у него есть признак жизни."""
    redis = _FakeRedis()
    run_id = uuid.uuid4()
    heartbeat = RunHeartbeat(redis, run_id)

    async with make_control(redis, run_id):
        assert await heartbeat.is_alive() is True

    # После завершения хода отметка снимается — иначе «Остановить» на
    # осиротевшем ходе не найдёт, что закрывать.
    assert redis.values.get(f"run:alive:{run_id}") is None


async def test_supervisor_lets_turn_stop_itself() -> None:
    """Кооперативная остановка не превращается в жёсткую: ход сворачивается сам."""
    redis = _FakeRedis()
    run_id = uuid.uuid4()

    async with make_control(redis, run_id) as control:

        async def turn() -> str:
            for _ in range(100):
                control.raise_if_stopped()
                await asyncio.sleep(0.01)
            return "не должно дойти сюда"

        await CancellationSignal(redis, run_id).request()
        with pytest.raises(TurnCancelled):
            await supervise(turn(), control)


async def test_supervisor_kills_hung_turn() -> None:
    """Ход, не реагирующий на остановку, снимается принудительно."""
    from app.ai.orchestration import cancellation

    redis = _FakeRedis()
    run_id = uuid.uuid4()
    original_grace = cancellation.GRACE_SECONDS
    cancellation.GRACE_SECONDS = 0.05
    hung = asyncio.Event()

    async def never_ends() -> None:
        hung.set()
        await asyncio.sleep(3600)

    try:
        async with make_control(redis, run_id) as control:
            await CancellationSignal(redis, run_id).request()
            with pytest.raises(TurnCancelled) as error:
                await supervise(never_ends(), control)
    finally:
        cancellation.GRACE_SECONDS = original_grace

    assert hung.is_set()
    assert error.value.kind == "user"


# --- Потерянные ходы --------------------------------------------------------


class _FakeResult:
    def __init__(self, items: list[Any], rowcount: int = 1) -> None:
        self._items = items
        self.rowcount = rowcount

    def scalars(self) -> Any:
        return self._items


class _RecoverySession:
    """Сессия-заглушка: отдаёт сообщения и делает вид, что UPDATE прошёл.

    `rowcount` настраивается: им проверяется поведение уборки, проигравшей
    гонку воркеру.
    """

    def __init__(self, messages: list[Any], *, claimed: bool = True) -> None:
        self._messages = messages
        self._rowcount = 1 if claimed else 0
        self.flushes = 0

    async def execute(self, _statement: Any) -> _FakeResult:
        return _FakeResult(self._messages, rowcount=self._rowcount)

    async def flush(self) -> None:
        self.flushes += 1


class _RecordingBus:
    def __init__(self) -> None:
        self.events: list[str] = []

    async def publish(self, _session: Any, **kwargs: Any) -> None:
        self.events.append(kwargs["event_type"].value)


class _FakeRun:
    def __init__(self, *, status: str, age_seconds: int) -> None:
        self.id = uuid.uuid4()
        self.status = status
        self.created_at = datetime.now(UTC) - timedelta(seconds=age_seconds)
        self.started_at = None
        self.finished_at: datetime | None = None
        self.error_message: str | None = None


class _FakeMessage:
    def __init__(self) -> None:
        self.status = MessageStatus.streaming
        self.content = ""


def make_recovery(
    redis: _FakeRedis, session: _RecoverySession, bus: _RecordingBus
) -> RunRecoveryService:
    return RunRecoveryService(
        session,  # type: ignore[arg-type]
        redis,  # type: ignore[arg-type]
        bus=bus,  # type: ignore[arg-type]
        grace_seconds=60,
    )


async def test_live_run_is_not_recovered() -> None:
    """Работающий ход трогать нельзя — иначе мы убьём чужую работу."""
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.running, age_seconds=600)
    await RunHeartbeat(redis, run.id).touch()

    session, bus = _RecoverySession([]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is False  # type: ignore[arg-type]
    assert run.status == RunStatus.running
    assert bus.events == []


async def test_young_run_is_not_recovered() -> None:
    """Только что поставленный в очередь ход ждёт своего воркера."""
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.queued, age_seconds=5)

    session, bus = _RecoverySession([]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is False  # type: ignore[arg-type]
    assert run.status == RunStatus.queued


async def test_just_claimed_run_is_not_recovered() -> None:
    """Ход, только что взятый воркером, ещё не успел отметиться живым.

    Замок «выполняется» появляется на мгновение раньше первой отметки. Если не
    считать его признаком жизни, уборка закрывала бы сообщение пользователя
    ровно в тот момент, когда работа над ним начинается.
    """
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.queued, age_seconds=600)
    redis.values[f"arq:in-progress:{turn_job_id(run.id)}"] = "1"

    assert await turn_is_waiting_for_worker(redis, run.id) is True  # type: ignore[arg-type]

    session, bus = _RecoverySession([]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is False  # type: ignore[arg-type]
    assert run.status == RunStatus.queued


async def test_queued_run_waiting_for_worker_is_not_recovered() -> None:
    """Ход, ждущий свободного воркера, закрывать нельзя.

    Признака жизни у него ещё нет — воркер к нему не приступал. Под нагрузкой
    ожидание легко превышает отсрочку, и без проверки очереди уборка молча
    выбрасывала бы сообщения пользователей.
    """
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.queued, age_seconds=600)
    redis.queue[default_queue_name] = {turn_job_id(run.id): 1.0}

    session, bus = _RecoverySession([]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is False  # type: ignore[arg-type]
    assert run.status == RunStatus.queued
    assert bus.events == []


async def test_queued_run_without_job_is_recovered() -> None:
    """Задача пропала из очереди — ход не выполнит уже никто."""
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.queued, age_seconds=600)

    session, bus = _RecoverySession([]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is True  # type: ignore[arg-type]
    assert run.status == RunStatus.timed_out
    assert bus.events == ["run_failed"]


async def test_recovery_yields_to_worker_that_took_the_run() -> None:
    """Уборка не закрывает ход, который воркер перехватил у неё под руками.

    Статус проверяется в самой записи: если строка уже изменилась, закрывать
    нечего — иначе пользователь увидел бы «прервано» у работающей задачи, за
    которую продолжает списываться бюджет.
    """
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.queued, age_seconds=600)

    session, bus = _RecoverySession([], claimed=False), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is False  # type: ignore[arg-type]
    assert run.status == RunStatus.queued
    assert bus.events == []


async def test_started_run_is_recovered_despite_queue_record() -> None:
    """Запись в очереди переживает смерть воркера — она не признак жизни.

    arq удаляет задачу из очереди только по завершении, поэтому для уже
    начатого хода вопрос решает только отметка воркера. Иначе ход, за который
    никто не отвечает, считался бы живым часами.
    """
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.running, age_seconds=600)
    redis.queue[default_queue_name] = {turn_job_id(run.id): 1.0}

    session, bus = _RecoverySession([]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is True  # type: ignore[arg-type]
    assert run.status == RunStatus.timed_out


async def test_lost_run_is_closed_with_event() -> None:
    """Ход без исполнителя закрывается, а интерфейс узнаёт об этом событием."""
    redis = _FakeRedis()
    run = _FakeRun(status=RunStatus.running, age_seconds=600)
    message = _FakeMessage()

    session, bus = _RecoverySession([message]), _RecordingBus()
    assert await make_recovery(redis, session, bus).recover_run(run) is True  # type: ignore[arg-type]

    assert run.status == RunStatus.timed_out
    assert run.finished_at is not None
    assert message.status == MessageStatus.failed
    assert message.content
    assert bus.events == ["run_failed"]


# --- Протокол вызовов инструментов ------------------------------------------


class _SilentPublisher:
    async def emit(self, *_args: Any, **_kwargs: Any) -> None:
        return

    async def planning(self, *_args: Any, **_kwargs: Any) -> None:
        return


class _OkTool(BaseTool):
    implementation_key = "ok_tool"

    def __init__(self) -> None:
        super().__init__(name="ok_tool", description="", config={})

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}}

    async def execute(self, _arguments: dict[str, Any], _context: ToolContext) -> ToolResult:
        return ToolResult(content="готово", summary="готово")


class _BrokenTool(_OkTool):
    implementation_key = "broken_tool"

    def __init__(self) -> None:
        BaseTool.__init__(self, name="broken_tool", description="", config={})

    async def execute(self, _arguments: dict[str, Any], _context: ToolContext) -> ToolResult:
        raise RuntimeError("инструмент упал")


def make_engine() -> ConversationEngine:
    """Движок с заглушками: проверяется только его собственная логика."""
    return ConversationEngine(
        guard=SessionGuard(None),  # type: ignore[arg-type]
        gateway=None,  # type: ignore[arg-type]
        publisher=_SilentPublisher(),  # type: ignore[arg-type]
        repository=None,  # type: ignore[arg-type]
        memory=None,  # type: ignore[arg-type]
        budget=RunBudget.from_settings(get_settings()),
        control=make_control(_FakeRedis(), uuid.uuid4()),
        document_builder=None,
    )


async def test_every_tool_call_gets_an_answer() -> None:
    """Вызов без ответа ломает диалог с моделью на следующей же итерации.

    Провайдер отвергает историю, в которой у `tool_call` нет парного ответа,
    поэтому упавший и несуществующий инструменты обязаны вернуть текст, а не
    исчезнуть.
    """
    engine = make_engine()
    tools: dict[str, BaseTool] = {"ok_tool": _OkTool(), "broken_tool": _BrokenTool()}
    calls = [
        ToolCall(id="call_1", name="ok_tool", arguments={}),
        ToolCall(id="call_2", name="broken_tool", arguments={}),
        ToolCall(id="call_3", name="unknown_tool", arguments={}),
    ]
    context = ToolContext(
        run_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        agent_key="alex",
        step_key="alex",
    )

    messages = await engine._execute_tool_calls(calls, tools, context)

    assert [message.tool_call_id for message in messages] == ["call_1", "call_2", "call_3"]
    assert all(message.content for message in messages)
    assert "недоступен" in messages[2].content


# --- История диалога --------------------------------------------------------


def test_history_query_skips_placeholder_answer() -> None:
    """Пустое сообщение Alex не должно попадать модели в историю.

    Плейсхолдер ответа создаётся до вызова модели и оказывается последней
    репликой диалога. Модель, увидев свою пустую реплику в конце, дописывала
    её короткой фразой вместо полноценной работы с агентами.
    """
    sql = " ".join(str(recent_messages_query(uuid.uuid4())).split())

    # Условие про пустой текст и статус относится только к ответам Alex.
    assert "messages.role = :role_2 AND messages.status = :status_1" in sql
    assert "messages.content != :content_1" in sql


def test_history_query_keeps_user_message_without_text() -> None:
    """Сообщение из одних вложений — тоже запрос, и модель обязана его увидеть."""
    sql = " ".join(str(recent_messages_query(uuid.uuid4())).split())

    # Реплика пользователя проходит по своей ветке условия, без проверок
    # текста и статуса: иначе сообщение с одними файлами исчезло бы.
    assert "messages.role = :role_1 OR" in sql
