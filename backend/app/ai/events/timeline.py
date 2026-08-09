"""Пайплайн хода: свёртка потока событий в дерево узлов.

Зачем нужен отдельный слой
--------------------------
Поток событий — это лента фактов («Alex написал кусок текста», «начался вызов
инструмента», «агент закончил»). Пользователю нужна не лента, а **структура**:
что Alex писал, что вызывал, что делали вызванные агенты и какими инструментами
они пользовались — в том порядке, в котором это происходило.

    текст Alex
      ├ инструмент web_search            ✓ 4.1 с
      ├ агент «Аналитик рынка»           ✓ 38 с
      │    ├ инструмент web_search       ✓
      │    └ инструмент knowledge_search ✓
    текст Alex
      ├ агент «Финансист»                ✓
      └ агент «Маркетолог»               ✓
    текст Alex

Свёртка **детерминирована и идемпотентна**: одна и та же последовательность
событий всегда даёт одно и то же дерево. Поэтому она выполняется дважды и
независимо — в браузере (живой ход, `frontend/src/lib/timeline.ts`) и здесь
(сохранение готового пайплайна в сообщение). Правила обеих реализаций обязаны
совпадать; любое изменение вносится в оба файла и покрывается тестом.

Безопасность: на вход подаются уже санитизированные события (`sanitize_payload`
на публикации), а текст ответа дополнительно прогоняется через
`scan_agent_output` — то же правило, что и для итогового содержимого сообщения.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.ai.agents.guardrails import scan_agent_output
from app.ai.events.types import EventType, RunEventModel

#: Статусы вызова инструмента.
ToolStatus = Literal["running", "ok", "failed", "timeout", "interrupted"]
#: Статусы работы вызванного агента.
AgentStatus = Literal["running", "completed", "failed", "skipped", "interrupted"]


class ToolNode(BaseModel):
    """Один вызов инструмента — Alex или вызванным агентом."""

    kind: Literal["tool"] = "tool"
    id: str
    call_id: str = ""
    tool_key: str = ""
    tool_name: str = ""
    status: ToolStatus = "running"
    #: Безопасная для показа часть аргументов (`BaseTool.display_input`).
    input: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
    sources: list[dict[str, str]] = Field(default_factory=list)
    duration_seconds: float | None = None


class AgentNode(BaseModel):
    """Работа вызванного агента вместе с его вызовами инструментов."""

    kind: Literal["agent"] = "agent"
    id: str
    step_key: str = ""
    agent_key: str = ""
    agent_name: str = ""
    objective: str = ""
    status: AgentStatus = "running"
    summary: str = ""
    highlights: list[str] = Field(default_factory=list)
    #: Последнее сообщение о прогрессе — показывается, пока агент работает.
    progress: str = ""
    duration_seconds: float | None = None
    avatar_url: str | None = None
    children: list[ToolNode] = Field(default_factory=list)


class TextNode(BaseModel):
    """Связный фрагмент ответа Alex между вызовами."""

    kind: Literal["text"] = "text"
    id: str
    text: str = ""


class PlanNode(BaseModel):
    """Рабочий план (todo-лист) Alex. Обновляется на месте, не дублируется."""

    kind: Literal["plan"] = "plan"
    id: str
    items: list[dict[str, str]] = Field(default_factory=list)
    note: str = ""


class ArtifactNode(BaseModel):
    """Готовый документ, созданный по ходу работы."""

    kind: Literal["artifact"] = "artifact"
    id: str
    artifact: dict[str, Any] = Field(default_factory=dict)


class ErrorNode(BaseModel):
    """Сбой, о котором пользователю сказали по ходу работы."""

    kind: Literal["error"] = "error"
    id: str
    message: str = ""


TimelineNode = TextNode | ToolNode | AgentNode | PlanNode | ArtifactNode | ErrorNode

#: События, после которых незавершённые узлы больше не могут завершиться.
_TERMINAL_EVENTS = frozenset(
    {EventType.run_finished, EventType.run_failed, EventType.run_cancelled}
)


class TimelineBuilder:
    """Сворачивает события хода в дерево узлов пайплайна."""

    def __init__(self) -> None:
        self._nodes: list[TimelineNode] = []
        self._agents: dict[str, AgentNode] = {}
        self._plan: PlanNode | None = None
        self._last_seq = 0

    @property
    def nodes(self) -> list[TimelineNode]:
        return self._nodes

    def apply(self, event: RunEventModel) -> None:
        """Применяет одно событие. Неизвестные события игнорируются.

        События, уже учтённые в свёртке, отбрасываются по `seq`: после
        переподключения к потоку часть событий приходит повторно, и без этой
        проверки в ленте появлялись бы дубли карточек.
        """
        if event.seq <= self._last_seq:
            return
        self._last_seq = event.seq

        handler = _HANDLERS.get(event.type)
        if handler is not None:
            handler(self, event)
        if event.type in _TERMINAL_EVENTS:
            self._interrupt_unfinished()

    # --- Обработчики событий -------------------------------------------------

    def _on_message_delta(self, event: RunEventModel) -> None:
        """Текст приклеивается к последнему текстовому узлу.

        Новый узел начинается только после вызова инструмента или агента —
        так текст естественно разбивается на фрагменты «до» и «после» работы.
        """
        text = _text(event, "text")
        if not text:
            return
        tail = self._nodes[-1] if self._nodes else None
        if isinstance(tail, TextNode):
            tail.text += text
        else:
            self._nodes.append(TextNode(id=_node_id(event), text=text))

    def _on_tool_started(self, event: RunEventModel) -> None:
        node = ToolNode(
            id=_node_id(event),
            call_id=_text(event, "call_id"),
            tool_key=_text(event, "tool_key"),
            tool_name=_text(event, "tool_name") or _text(event, "tool_key"),
            input=_mapping(event, "display_input"),
        )
        owner = self._agents.get(_text(event, "step_key"))
        if owner is not None:
            owner.children.append(node)
        else:
            self._nodes.append(node)

    def _on_tool_finished(self, event: RunEventModel) -> None:
        node = self._find_tool(event)
        if node is None:
            return
        status = _text(event, "status")
        node.status = status if status in ("ok", "failed", "timeout") else "failed"
        node.summary = _text(event, "summary")
        node.sources = [item for item in _sequence(event, "sources") if isinstance(item, dict)]
        node.duration_seconds = _number(event, "duration_seconds")

    def _on_agent_started(self, event: RunEventModel) -> None:
        step_key = _text(event, "step_key")
        if step_key in self._agents:
            return  # повтор события (например, после переподключения)
        node = AgentNode(
            id=_node_id(event),
            step_key=step_key,
            agent_key=_text(event, "agent_key"),
            agent_name=_text(event, "agent_name") or _text(event, "agent_key"),
            objective=_text(event, "objective"),
            avatar_url=_text(event, "avatar_url") or None,
        )
        self._agents[step_key] = node
        self._nodes.append(node)

    def _on_agent_progress(self, event: RunEventModel) -> None:
        node = self._agents.get(_text(event, "step_key"))
        if node is not None:
            node.progress = _text(event, "message")

    def _on_agent_result(self, event: RunEventModel) -> None:
        node = self._agents.get(_text(event, "step_key"))
        if node is None:
            return
        node.summary = _text(event, "summary") or node.summary
        node.highlights = [str(item) for item in _sequence(event, "highlights")]

    def _on_agent_finished(self, event: RunEventModel) -> None:
        node = self._agents.get(_text(event, "step_key"))
        if node is None:
            return
        status = _text(event, "status")
        node.status = status if status in ("completed", "skipped", "failed") else "failed"
        node.summary = _text(event, "summary") or node.summary
        node.duration_seconds = _number(event, "duration_seconds")
        node.progress = ""
        for child in node.children:
            if child.status == "running":
                child.status = "interrupted"

    def _on_plan_updated(self, event: RunEventModel) -> None:
        """План живёт одним узлом: обновление не создаёт новую карточку."""
        items = [
            {
                "id": str(item.get("id") or ""),
                "title": str(item.get("title") or ""),
                "status": str(item.get("status") or "pending"),
            }
            for item in _sequence(event, "steps")
            if isinstance(item, dict) and item.get("title")
        ]
        if not items:
            return
        if self._plan is None:
            self._plan = PlanNode(id=_node_id(event))
            self._nodes.append(self._plan)
        self._plan.items = items
        self._plan.note = _text(event, "reason")

    def _on_artifact_ready(self, event: RunEventModel) -> None:
        self._nodes.append(ArtifactNode(id=_node_id(event), artifact=dict(event.payload)))

    def _on_error(self, event: RunEventModel) -> None:
        message = _text(event, "message")
        if not message:
            return
        node = self._agents.get(_text(event, "step_key"))
        if node is not None:
            node.summary = node.summary or message
            return
        self._nodes.append(ErrorNode(id=_node_id(event), message=message))

    # --- Вспомогательное -----------------------------------------------------

    def _find_tool(self, event: RunEventModel) -> ToolNode | None:
        """Ищет карточку вызова, которую закрывает это событие.

        Основной ключ — `call_id`: он различает одновременные вызовы одного и
        того же инструмента. Запасной путь по `tool_key` оставлен для событий,
        записанных до появления `call_id`.
        """
        owner = self._agents.get(_text(event, "step_key"))
        scope: list[ToolNode] = (
            owner.children
            if owner is not None
            else [node for node in self._nodes if isinstance(node, ToolNode)]
        )
        call_id = _text(event, "call_id")
        if call_id:
            for node in reversed(scope):
                if node.call_id == call_id:
                    return node
        tool_key = _text(event, "tool_key")
        for node in reversed(scope):
            if node.tool_key == tool_key and node.status == "running":
                return node
        return None

    def _interrupt_unfinished(self) -> None:
        """Ход закончился — то, что осталось «в работе», уже не завершится."""
        for node in self._nodes:
            if isinstance(node, ToolNode) and node.status == "running":
                node.status = "interrupted"
            elif isinstance(node, AgentNode):
                if node.status == "running":
                    node.status = "interrupted"
                for child in node.children:
                    if child.status == "running":
                        child.status = "interrupted"


_HANDLERS = {
    EventType.message_delta: TimelineBuilder._on_message_delta,
    EventType.tool_started: TimelineBuilder._on_tool_started,
    EventType.tool_finished: TimelineBuilder._on_tool_finished,
    EventType.delegation_started: TimelineBuilder._on_agent_started,
    EventType.agent_started: TimelineBuilder._on_agent_started,
    EventType.agent_progress: TimelineBuilder._on_agent_progress,
    EventType.agent_result: TimelineBuilder._on_agent_result,
    EventType.delegation_finished: TimelineBuilder._on_agent_finished,
    EventType.agent_finished: TimelineBuilder._on_agent_finished,
    EventType.plan_updated: TimelineBuilder._on_plan_updated,
    EventType.artifact_ready: TimelineBuilder._on_artifact_ready,
    EventType.error: TimelineBuilder._on_error,
}


def build_timeline(events: Iterable[RunEventModel]) -> list[dict[str, Any]]:
    """Строит пайплайн хода для сохранения в сообщении.

    Текстовые фрагменты дополнительно проверяются `scan_agent_output`: в
    сохранённой истории не должно остаться того, что не должно было уйти
    наружу, даже если это уже мелькнуло в живом потоке.
    """
    builder = TimelineBuilder()
    for event in events:
        builder.apply(event)

    result: list[dict[str, Any]] = []
    for node in builder.nodes:
        if isinstance(node, TextNode):
            node.text, _ = scan_agent_output(node.text)
            if not node.text.strip():
                continue
        result.append(node.model_dump())
    return result


def _text(event: RunEventModel, key: str) -> str:
    value = event.payload.get(key)
    return value if isinstance(value, str) else ""


def _number(event: RunEventModel, key: str) -> float | None:
    value = event.payload.get(key)
    return float(value) if isinstance(value, int | float) else None


def _sequence(event: RunEventModel, key: str) -> list[Any]:
    value = event.payload.get(key)
    return value if isinstance(value, list) else []


def _mapping(event: RunEventModel, key: str) -> dict[str, Any]:
    value = event.payload.get(key)
    return value if isinstance(value, dict) else {}


def _node_id(event: RunEventModel) -> str:
    """Идентификатор узла выводится из seq — он одинаков на сервере и клиенте."""
    return f"e{event.seq}"
