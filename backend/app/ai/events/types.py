"""Типы событий процесса выполнения и их безопасная сериализация.

ГЛАВНОЕ ПРАВИЛО БЕЗОПАСНОСТИ
----------------------------
Наружу уходит только то, что явно разрешено. Пользователь видит **что** делает
система, но не видит **как модель рассуждает**: chain-of-thought, системные
промпты, содержимое инструкций, ключи и сырые ответы провайдера никогда не
попадают в событие.

Механика защиты трёхслойная:
  1. `EventType` — закрытый белый список типов событий;
  2. `ALLOWED_PAYLOAD_FIELDS` — белый список полей для каждого типа;
  3. `sanitize_payload()` — вырезает запрещённые ключи, обрезает длину строк
     и выполняется **всегда**, даже если вызывающий код уже «уверен».

Резюме этапов («сейчас анализирую конкурентов») — это не chain-of-thought:
их формирует не модель в свободной форме, а строго заданное поле
структурированного ответа, ограниченное по длине.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

MAX_STRING_LENGTH = 2000
MAX_LIST_ITEMS = 50


class EventType(StrEnum):
    """Белый список событий, которые может увидеть пользователь."""

    # Жизненный цикл запуска
    run_started = "run_started"
    run_finished = "run_finished"
    run_failed = "run_failed"
    run_cancelled = "run_cancelled"

    # Ответ Alex в чате (потоковая генерация)
    message_started = "message_started"
    message_delta = "message_delta"
    message_completed = "message_completed"

    # Планирование (Alex)
    thinking_started = "thinking_started"
    planning = "planning"
    plan_ready = "plan_ready"
    plan_updated = "plan_updated"

    # Делегирование специализированным агентам
    delegation_started = "delegation_started"
    delegation_finished = "delegation_finished"

    # Специализированные агенты
    agent_started = "agent_started"
    agent_progress = "progress"
    agent_result = "result"
    agent_finished = "agent_finished"

    # Инструменты
    tool_started = "tool_started"
    tool_finished = "tool_finished"

    # Прочее
    knowledge_searched = "knowledge_searched"
    artifact_ready = "artifact_ready"
    budget_warning = "budget_warning"
    error = "error"
    heartbeat = "heartbeat"


#: Разрешённые поля payload для каждого типа события.
#: Всё, чего здесь нет, будет вырезано `sanitize_payload`.
ALLOWED_PAYLOAD_FIELDS: dict[EventType, frozenset[str]] = {
    EventType.run_started: frozenset({"run_id", "title", "project_id"}),
    EventType.run_finished: frozenset(
        {"run_id", "status", "duration_seconds", "steps_completed", "cost_usd"}
    ),
    EventType.run_failed: frozenset({"run_id", "reason", "stage"}),
    EventType.run_cancelled: frozenset({"run_id", "reason"}),
    EventType.message_started: frozenset({"message_id", "agent_key"}),
    # `text` — фрагмент видимого ответа Alex, а не его внутренние рассуждения.
    EventType.message_delta: frozenset({"message_id", "text"}),
    # Полный текст ответа сюда не кладём: клиент уже собрал его из дельт,
    # а обрезка длинного документа до лимита события исказила бы результат.
    EventType.message_completed: frozenset(
        {"message_id", "artifacts", "cost_usd", "agents_used", "duration_seconds"}
    ),
    EventType.delegation_started: frozenset(
        {"step_key", "agent_key", "agent_name", "objective", "avatar_url"}
    ),
    EventType.delegation_finished: frozenset(
        {"step_key", "agent_key", "agent_name", "status", "summary", "duration_seconds"}
    ),
    EventType.thinking_started: frozenset({"agent_key", "agent_name", "message"}),
    EventType.planning: frozenset({"agent_key", "message", "stage"}),
    EventType.plan_ready: frozenset({"steps", "strategy", "estimated_steps"}),
    EventType.plan_updated: frozenset({"steps", "reason", "added_steps"}),
    EventType.agent_started: frozenset(
        {"step_key", "agent_key", "agent_name", "objective", "wave", "avatar_url"}
    ),
    EventType.agent_progress: frozenset({"step_key", "agent_key", "message", "percent", "stage"}),
    EventType.agent_result: frozenset(
        {"step_key", "agent_key", "summary", "highlights", "sections"}
    ),
    EventType.agent_finished: frozenset(
        {"step_key", "agent_key", "status", "duration_seconds", "tool_calls"}
    ),
    # `call_id` — идентификатор конкретного вызова. Без него два одновременных
    # вызова одного инструмента невозможно различить, и UI дублирует карточки.
    EventType.tool_started: frozenset(
        {"call_id", "step_key", "agent_key", "tool_key", "tool_name", "display_input"}
    ),
    EventType.tool_finished: frozenset(
        {
            "call_id",
            "step_key",
            "agent_key",
            "tool_key",
            "status",
            "summary",
            "sources",
            "duration_seconds",
        }
    ),
    EventType.knowledge_searched: frozenset(
        {"step_key", "agent_key", "query", "matches", "knowledge_base"}
    ),
    EventType.artifact_ready: frozenset(
        {"artifact_id", "kind", "title", "download_url", "size_bytes"}
    ),
    EventType.budget_warning: frozenset({"kind", "message", "used_percent"}),
    EventType.error: frozenset({"step_key", "agent_key", "code", "message", "recoverable"}),
    EventType.heartbeat: frozenset({"ts"}),
}

#: Ключи, которые запрещены в payload при любых обстоятельствах.
FORBIDDEN_KEYS = frozenset(
    {
        "reasoning",
        "reasoning_content",
        "thinking",
        "chain_of_thought",
        "cot",
        "system_prompt",
        "prompt",
        "messages",
        "raw_response",
        "api_key",
        "authorization",
        "token",
        "secret",
        "credentials",
        "internal_notes",
        "scratchpad",
    }
)


class RunEventModel(BaseModel):
    """Событие в том виде, в котором оно уходит в SSE и сохраняется в БД."""

    seq: int = Field(ge=0)
    type: EventType
    run_id: str
    step_key: str | None = None
    agent_key: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def to_sse_data(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "type": self.type.value,
            "run_id": self.run_id,
            "step_key": self.step_key,
            "agent_key": self.agent_key,
            "payload": self.payload,
            "ts": self.ts.isoformat(),
        }


def _truncate(value: Any) -> Any:
    """Ограничивает размер значений, чтобы событие не стало каналом утечки."""
    if isinstance(value, str):
        return value[:MAX_STRING_LENGTH]
    if isinstance(value, list):
        return [_truncate(item) for item in value[:MAX_LIST_ITEMS]]
    if isinstance(value, dict):
        return {
            key: _truncate(item) for key, item in value.items() if key.lower() not in FORBIDDEN_KEYS
        }
    return value


def sanitize_payload(event_type: EventType, payload: dict[str, Any]) -> dict[str, Any]:
    """Оставляет только разрешённые для этого типа события поля.

    Вызывается на единственном пути публикации событий (`EventPublisher`),
    поэтому обойти её нельзя.
    """
    allowed = ALLOWED_PAYLOAD_FIELDS.get(event_type, frozenset())
    clean: dict[str, Any] = {}
    for key, value in payload.items():
        if key not in allowed or key.lower() in FORBIDDEN_KEYS:
            continue
        clean[key] = _truncate(value)
    return clean
