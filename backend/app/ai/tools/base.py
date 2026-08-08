"""Контракт инструмента агента.

Инструмент — это изолированная возможность агента взаимодействовать с внешним
миром. Правила для любой реализации:

  * входные аргументы валидируются схемой, а не «доверием к модели»;
  * есть таймаут и лимит вызовов на запуск;
  * внешние вызовы идут только через SSRF-guard (`app.core.net`);
  * результат возвращается в двух видах: `content` для модели и `display`
    для пользователя (в SSE уходит только `display`).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.ai.providers.base import ToolSpec


@dataclass(slots=True)
class ToolContext:
    """Контекст выполнения инструмента.

    Содержит идентификаторы для изоляции данных: инструмент не может выйти
    за пределы компании, от имени которой выполняется запуск.
    """

    run_id: UUID
    company_id: UUID
    project_id: UUID
    agent_key: str
    step_key: str
    config: dict[str, Any] = field(default_factory=dict)
    # Идентификаторы баз знаний, доступных агенту (для knowledge_search).
    knowledge_base_ids: list[UUID] = field(default_factory=list)


@dataclass(slots=True)
class ToolResult:
    """Результат работы инструмента."""

    #: Текст, который увидит модель (уже обёрнутый как недоверенные данные).
    content: str
    #: Краткое человекочитаемое резюме для SSE-события.
    summary: str = ""
    #: Источники (ссылки), безопасные для показа пользователю.
    sources: list[dict[str, str]] = field(default_factory=list)
    #: Фактическая стоимость вызова, если инструмент платный.
    cost_usd: float = 0.0
    success: bool = True

    @classmethod
    def failure(cls, message: str) -> ToolResult:
        return cls(
            content=f"Инструмент завершился с ошибкой: {message}", summary=message, success=False
        )


class BaseTool(ABC):
    """Базовый класс инструмента."""

    #: Уникальный ключ реализации, по которому инструмент находится в реестре.
    implementation_key: str = ""

    def __init__(self, *, name: str, description: str, config: dict[str, Any]) -> None:
        self.name = name
        self.description = description
        self.config = config

    @property
    @abstractmethod
    def parameters_schema(self) -> dict[str, Any]:
        """JSON Schema аргументов инструмента."""

    @abstractmethod
    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        """Выполняет инструмент. Реализация обязана уважать таймаут контекста."""

    def to_spec(self) -> ToolSpec:
        """Описание инструмента для function calling."""
        return ToolSpec(
            name=self.name, description=self.description, parameters=self.parameters_schema
        )

    def display_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Что из аргументов безопасно показать пользователю в SSE.

        По умолчанию — ничего: каждая реализация решает осознанно.
        """
        return {}
