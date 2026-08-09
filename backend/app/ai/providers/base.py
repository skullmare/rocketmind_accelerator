"""Абстракция AI-провайдера.

Бизнес-логика работает только с этими типами и с протоколом `LLMProvider`.
Добавление нового провайдера = новая реализация протокола + регистрация.
Ни один модуль выше не знает про RouterAI.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class Role(StrEnum):
    system = "system"
    user = "user"
    assistant = "assistant"
    tool = "tool"


@dataclass(slots=True)
class ChatMessage:
    """Сообщение в диалоге с моделью."""

    role: Role
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None

    def to_wire(self) -> dict[str, Any]:
        """Сериализация в формат OpenAI-совместимого chat completions API."""
        message: dict[str, Any] = {"role": self.role.value, "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [call.to_wire() for call in self.tool_calls]
        if self.tool_call_id:
            message["tool_call_id"] = self.tool_call_id
        if self.name:
            message["name"] = self.name
        return message


@dataclass(slots=True)
class ToolCall:
    """Запрос модели на вызов инструмента."""

    id: str
    name: str
    arguments: dict[str, Any]

    def to_wire(self) -> dict[str, Any]:
        import json

        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": json.dumps(self.arguments)},
        }


@dataclass(slots=True)
class ToolSpec:
    """Описание инструмента для модели (function calling)."""

    name: str
    description: str
    parameters: dict[str, Any]

    def to_wire(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass(slots=True)
class Usage:
    """Потребление за один вызов.

    `cost_rub` — фактическая стоимость, сообщённая провайдером. Она точнее
    расчёта по прайс-листу: учитывает кэширование промпта, скидки и реальную
    модель, на которую RouterAI направил запрос. RouterAI стоимость в ответе
    не возвращает, поэтому обычно поле остаётся `None` и стоимость считается
    по ценам из `ai_models`.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cost_rub: float | None = None

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(slots=True)
class CompletionRequest:
    """Запрос к модели."""

    model: str
    messages: list[ChatMessage]
    temperature: float = 0.4
    max_output_tokens: int = 4096
    tools: list[ToolSpec] = field(default_factory=list)
    response_format: dict[str, Any] | None = None
    stop: list[str] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class CompletionResult:
    """Ответ модели.

    Поле с внутренними рассуждениями провайдера сюда **не попадает**: оно
    отбрасывается на границе адаптера, чтобы физически не могло утечь дальше.
    """

    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    finish_reason: str = "stop"

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


@dataclass(slots=True)
class StreamChunk:
    """Фрагмент потокового ответа.

    Пока идёт генерация, приходят чанки с `delta_text`. Последний чанк несёт
    `final` — собранный результат со всеми вызовами инструментов и usage.
    """

    delta_text: str = ""
    final: CompletionResult | None = None

    @property
    def is_final(self) -> bool:
        return self.final is not None


@runtime_checkable
class LLMProvider(Protocol):
    """Контракт провайдера языковых моделей."""

    name: str

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        """Выполняет запрос к модели и возвращает результат целиком."""
        ...

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        """Потоковая генерация: чанки текста, затем финальный результат."""
        ...

    async def aclose(self) -> None:
        """Освобождает ресурсы (HTTP-пул)."""
        ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Контракт провайдера эмбеддингов."""

    name: str
    dimensions: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def aclose(self) -> None: ...
