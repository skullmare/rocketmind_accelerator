"""Реестр реализаций инструментов и их сборка из записей БД.

Запись `tools` в БД описывает *конфигурацию* инструмента, а `implementation`
указывает на класс здесь. Это позволяет администратору создать, например, два
разных поисковых инструмента (быстрый и глубокий) на одной реализации.
"""

from __future__ import annotations

from typing import Any

from app.ai.tools.base import BaseTool
from app.ai.tools.knowledge_search import KnowledgeSearchTool
from app.ai.tools.web_search import WebSearchTool
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import Tool
from app.knowledge.vector_store import VectorStore

log = get_logger(__name__)

#: Единственное место, где перечислены доступные реализации инструментов.
TOOL_IMPLEMENTATIONS: dict[str, type[BaseTool]] = {
    WebSearchTool.implementation_key: WebSearchTool,
    KnowledgeSearchTool.implementation_key: KnowledgeSearchTool,
}


class ToolFactory:
    """Собирает готовые к вызову инструменты из записей БД.

    Секреты (API-ключи) подмешиваются здесь из настроек, а не хранятся в
    конфигурации инструмента в открытом виде.
    """

    def __init__(self, settings: Settings, vector_store: VectorStore) -> None:
        self._settings = settings
        self._vector_store = vector_store

    def build(self, tool: Tool, config_override: dict[str, Any] | None = None) -> BaseTool | None:
        """Создаёт инструмент или возвращает None, если реализация неизвестна."""
        implementation = TOOL_IMPLEMENTATIONS.get(tool.implementation)
        if implementation is None:
            log.error("unknown_tool_implementation", tool_key=tool.key, impl=tool.implementation)
            return None

        config = {
            **tool.config,
            **(config_override or {}),
            "timeout_seconds": tool.timeout_seconds,
            "cost_per_call_usd": tool.cost_per_call_usd,
        }
        config |= self._secrets_for(tool.implementation)

        if implementation is KnowledgeSearchTool:
            return KnowledgeSearchTool(
                name=tool.key,
                description=tool.description,
                config=config,
                vector_store=self._vector_store,
            )
        return implementation(name=tool.key, description=tool.description, config=config)

    def _secrets_for(self, implementation: str) -> dict[str, Any]:
        """Подмешивает ключ и адрес провайдера из конфигурации приложения.

        Секреты не хранятся в конфигурации инструмента в БД: администратор
        настраивает поведение, а доступы приходят из окружения.
        """
        if implementation == WebSearchTool.implementation_key:
            return {
                "api_key": self._settings.openrouter_api_key,
                "base_url": self._settings.openrouter_base_url,
                "model": self._settings.web_search_model,
            }
        return {}
