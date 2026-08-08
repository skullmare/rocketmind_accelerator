"""Инструмент поиска по подключённым базам знаний.

Изоляция обеспечивается на уровне запроса: поиск идёт только по базам знаний,
идентификаторы которых пришли в `ToolContext` (они собраны из связей агента
и проверены на принадлежность компании запуска). Модель не может подставить
чужой `knowledge_base_id` — параметра с таким смыслом просто нет в схеме.
"""

from __future__ import annotations

from typing import Any

from app.ai.agents.guardrails import wrap_untrusted
from app.ai.tools.base import BaseTool, ToolContext, ToolResult
from app.core.logging import get_logger
from app.knowledge.vector_store import VectorSearchQuery, VectorStore

log = get_logger(__name__)

MAX_RESULTS = 8


class KnowledgeSearchTool(BaseTool):
    """Семантический поиск по документам компании и методологиям Rocketmin."""

    implementation_key = "knowledge_search"

    def __init__(
        self, *, name: str, description: str, config: dict[str, Any], vector_store: VectorStore
    ) -> None:
        super().__init__(name=name, description=description, config=config)
        self._vector_store = vector_store

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Что нужно найти в подключённых базах знаний.",
                    "maxLength": 500,
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_RESULTS,
                    "description": "Сколько фрагментов вернуть (по умолчанию 5).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        }

    def display_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return {"query": str(arguments.get("query", ""))[:200]}

    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return ToolResult.failure("Пустой поисковый запрос")
        if not context.knowledge_base_ids:
            return ToolResult(
                content="К агенту не подключено ни одной базы знаний.",
                summary="Базы знаний не подключены",
            )

        limit = min(int(arguments.get("limit") or 5), MAX_RESULTS)
        matches = await self._vector_store.search(
            VectorSearchQuery(
                text=query,
                knowledge_base_ids=context.knowledge_base_ids,
                company_id=context.company_id,
                limit=limit,
            )
        )
        if not matches:
            return ToolResult(
                content="В подключённых базах знаний ничего не найдено по этому запросу.",
                summary="Совпадений не найдено",
            )

        fragments = "\n\n".join(
            f"[Фрагмент {index}] Документ: {match.document_title}\n{match.content}"
            for index, match in enumerate(matches, start=1)
        )
        return ToolResult(
            content=wrap_untrusted(fragments, source="knowledge_base"),
            summary=f"Найдено фрагментов: {len(matches)}",
            sources=[{"title": match.document_title, "url": ""} for match in matches],
        )
