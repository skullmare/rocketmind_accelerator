"""Инструменты Alex: делегирование, рабочий план, генерация документов.

Это прямой аналог механики Claude Code, перенесённый в бизнес-домен:

  * `delegate_to_agent` ≈ Task-субагент. Alex поручает узкую задачу
    специализированному агенту, тот работает в своём контексте со своими
    инструментами и возвращает результат. Несколько вызовов в одном ответе
    модели выполняются параллельно.
  * `update_plan` ≈ todo-лист. Alex ведёт видимый пользователю план работы и
    отмечает прогресс. План — часть наблюдаемости, а не внутреннее состояние.
  * `create_document` — материализация результата в файл (PDF/Markdown),
    который пользователь скачивает.

Ключевое ограничение: субагент не может делегировать дальше (нет этого
инструмента в его наборе). Это делает граф вызовов заведомо неглубоким и
исключает бесконечную рекурсию агентов.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.ai.tools.base import BaseTool, ToolContext, ToolResult
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_OBJECTIVE_CHARS = 2000
MAX_PLAN_ITEMS = 20


@dataclass(slots=True)
class DelegationRequest:
    """Поручение специализированному агенту."""

    agent_key: str
    objective: str
    context_hint: str = ""


@dataclass(slots=True)
class DelegationOutcome:
    """Результат работы субагента."""

    agent_key: str
    agent_name: str
    summary: str
    content: str
    success: bool = True


#: Диспетчер, который умеет выполнить поручение. Реализация — в движке диалога.
Dispatcher = Callable[[DelegationRequest, ToolContext], Awaitable[DelegationOutcome]]

#: Обновление плана: принимает список пунктов и публикует событие.
PlanUpdater = Callable[[list[dict[str, str]], str], Awaitable[None]]

#: Генератор документов: (title, markdown, kind) → описание артефакта.
DocumentBuilder = Callable[[str, str, str], Awaitable[dict[str, Any]]]


class DelegateToAgentTool(BaseTool):
    """Передаёт задачу специализированному агенту."""

    implementation_key = "delegate_to_agent"

    def __init__(
        self,
        *,
        description: str,
        available_agents: list[tuple[str, str, str]],
        dispatcher: Dispatcher,
    ) -> None:
        super().__init__(name="delegate_to_agent", description=description, config={})
        self._available = available_agents
        self._dispatcher = dispatcher

    @property
    def parameters_schema(self) -> dict[str, Any]:
        catalog = "\n".join(
            f"- {key}: {name} — {purpose}" for key, name, purpose in self._available
        )
        return {
            "type": "object",
            "properties": {
                "agent_key": {
                    "type": "string",
                    "enum": [key for key, _, _ in self._available],
                    "description": f"Ключ агента. Доступны:\n{catalog}",
                },
                "objective": {
                    "type": "string",
                    "maxLength": MAX_OBJECTIVE_CHARS,
                    "description": (
                        "Самодостаточная постановка задачи: что нужно сделать, "
                        "по какому рынку/продукту, какой результат ожидается. "
                        "Агент не видит диалог — вся нужная информация должна быть здесь."
                    ),
                },
                "context_hint": {
                    "type": "string",
                    "maxLength": MAX_OBJECTIVE_CHARS,
                    "description": "Факты из диалога и результаты других агентов, нужные для работы.",
                },
            },
            "required": ["agent_key", "objective"],
            "additionalProperties": False,
        }

    def display_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return {
            "agent_key": str(arguments.get("agent_key", ""))[:64],
            "objective": str(arguments.get("objective", ""))[:300],
        }

    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        agent_key = str(arguments.get("agent_key") or "").strip()
        objective = str(arguments.get("objective") or "").strip()

        if not agent_key or not objective:
            return ToolResult.failure("Нужно указать агента и задачу")
        if agent_key not in {key for key, _, _ in self._available}:
            # Модель попыталась вызвать несуществующего агента.
            return ToolResult.failure(f"Агент «{agent_key}» недоступен")

        outcome = await self._dispatcher(
            DelegationRequest(
                agent_key=agent_key,
                objective=objective[:MAX_OBJECTIVE_CHARS],
                context_hint=str(arguments.get("context_hint") or "")[:MAX_OBJECTIVE_CHARS],
            ),
            context,
        )
        if not outcome.success:
            return ToolResult.failure(outcome.summary)

        return ToolResult(
            content=(f"Результат агента «{outcome.agent_name}»:\n\n{outcome.content}"),
            summary=outcome.summary,
        )


class UpdatePlanTool(BaseTool):
    """Ведение видимого пользователю плана работы."""

    implementation_key = "update_plan"

    def __init__(self, *, updater: PlanUpdater) -> None:
        super().__init__(
            name="update_plan",
            description=(
                "Создай или обнови план работы над задачей. Пользователь видит его в реальном "
                "времени. Используй для задач из нескольких этапов: сначала создай план "
                "со статусами pending, затем отмечай in_progress и done по мере работы. "
                "Для коротких ответов и уточняющих вопросов план не нужен."
            ),
            config={},
        )
        self._updater = updater

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "maxItems": MAX_PLAN_ITEMS,
                    "description": "Полный список пунктов плана (передавай целиком при каждом обновлении).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "maxLength": 64},
                            "title": {"type": "string", "maxLength": 200},
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "done", "skipped"],
                            },
                        },
                        "required": ["id", "title", "status"],
                        "additionalProperties": False,
                    },
                },
                "note": {
                    "type": "string",
                    "maxLength": 300,
                    "description": "Короткое пояснение, что изменилось в плане.",
                },
            },
            "required": ["items"],
            "additionalProperties": False,
        }

    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        raw_items = arguments.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return ToolResult.failure("План не может быть пустым")

        items = [
            {
                "id": str(item.get("id") or f"step_{index}")[:64],
                "title": str(item.get("title") or "")[:200],
                "status": str(item.get("status") or "pending"),
            }
            for index, item in enumerate(raw_items[:MAX_PLAN_ITEMS], start=1)
            if isinstance(item, dict) and str(item.get("title") or "").strip()
        ]
        if not items:
            return ToolResult.failure("В плане нет корректных пунктов")

        note = str(arguments.get("note") or "")[:300]
        await self._updater(items, note)

        done = sum(1 for item in items if item["status"] == "done")
        return ToolResult(
            content=f"План обновлён: {done} из {len(items)} пунктов выполнено.",
            summary=f"План: {done}/{len(items)}",
        )


class CreateDocumentTool(BaseTool):
    """Формирование итогового документа для скачивания."""

    implementation_key = "create_document"

    def __init__(self, *, builder: DocumentBuilder) -> None:
        super().__init__(
            name="create_document",
            description=(
                "Собери итоговый документ, который пользователь сможет скачать "
                "(бизнес-план, стратегия, отчёт, финансовая модель). Используй, когда "
                "результат объёмный и его нужно сохранить, а не просто показать в чате."
            ),
            config={},
        )
        self._builder = builder

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "title": {"type": "string", "maxLength": 200},
                "format": {
                    "type": "string",
                    "enum": ["pdf", "markdown"],
                    "description": "PDF — для готовых к отправке документов, markdown — для черновиков.",
                },
                "content": {
                    "type": "string",
                    "maxLength": 120_000,
                    "description": "Полное содержимое документа в Markdown: заголовки, таблицы, списки, цифры.",
                },
            },
            "required": ["title", "content"],
            "additionalProperties": False,
        }

    def display_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return {"title": str(arguments.get("title", ""))[:200]}

    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        title = str(arguments.get("title") or "").strip()
        content = str(arguments.get("content") or "").strip()
        if not title or not content:
            return ToolResult.failure("Нужны заголовок и содержимое документа")

        artifact = await self._builder(title, content, str(arguments.get("format") or "pdf"))
        return ToolResult(
            content=f"Документ «{title}» создан и доступен пользователю для скачивания.",
            summary=f"Документ готов: {title}",
            sources=[{"title": title, "url": str(artifact.get("download_url", ""))}],
        )
