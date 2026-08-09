"""Адаптер RouterAI (OpenAI-совместимый chat completions API).

Единственное место в системе, знающее про RouterAI. Здесь же выполняется
критичная для безопасности операция: **отбрасывание полей с внутренними
рассуждениями модели** (`reasoning`, `reasoning_details`) до того, как ответ
попадёт в доменные объекты.

Стоимость вызова RouterAI в ответе `chat/completions` не возвращает — её
отдаёт отдельный запрос `GET /v1/generation`. Второй HTTP-запрос на каждый
вызов модели стоил бы дороже, чем даёт точность, поэтому стоимость считается
по прайс-листу каталога (цены RouterAI публикует в рублях — в той же валюте,
в которой ведётся баланс).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.ai.providers.base import (
    CompletionRequest,
    CompletionResult,
    StreamChunk,
    ToolCall,
    Usage,
)
from app.core.errors import ExternalServiceError
from app.core.logging import get_logger
from app.core.net import build_api_client

log = get_logger(__name__)


class RouterAIProvider:
    """Провайдер моделей через RouterAI."""

    name = "routerai"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout_seconds: float,
    ) -> None:
        if not api_key:
            raise ValueError("ROUTERAI_API_KEY не задан")
        self._client = build_api_client(
            base_url,
            timeout=timeout_seconds,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        payload = self._build_payload(request)
        try:
            response = await self._client.post("/chat/completions", json=payload)
        except httpx.TimeoutException as exc:
            raise ExternalServiceError("Модель не ответила в отведённое время") from exc
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Ошибка обращения к провайдеру модели") from exc

        if response.status_code == 429:
            raise ExternalServiceError(
                "Провайдер модели ограничил частоту запросов",
                details={"retry_after": response.headers.get("retry-after")},
            )
        if response.status_code >= 400:
            # Тело ответа может содержать эхо промпта — наружу его не отдаём.
            log.error(
                "routerai_error",
                status=response.status_code,
                body=response.text[:500],
                model=request.model,
            )
            raise ExternalServiceError(f"Провайдер модели вернул ошибку {response.status_code}")

        return self._parse_response(response.json(), request.model)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        """Потоковая генерация ответа.

        Дельты с внутренними рассуждениями модели (`reasoning`) сознательно
        не читаются: пользователю уходит только основной текст ответа.
        """
        payload = self._build_payload(request) | {"stream": True}
        accumulator = _StreamAccumulator(requested_model=request.model)

        try:
            async with self._client.stream("POST", "/chat/completions", json=payload) as response:
                if response.status_code >= 400:
                    await response.aread()
                    log.error("routerai_stream_error", status=response.status_code)
                    raise ExternalServiceError(
                        f"Провайдер модели вернул ошибку {response.status_code}"
                    )

                async for line in response.aiter_lines():
                    delta = accumulator.consume_line(line)
                    if delta:
                        yield StreamChunk(delta_text=delta)
        except httpx.TimeoutException as exc:
            raise ExternalServiceError("Модель не ответила в отведённое время") from exc
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Ошибка обращения к провайдеру модели") from exc

        yield StreamChunk(final=accumulator.build_result())

    def _build_payload(self, request: CompletionRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [message.to_wire() for message in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
        }
        if request.tools:
            payload["tools"] = [tool.to_wire() for tool in request.tools]
            payload["tool_choice"] = "auto"
        if request.response_format:
            payload["response_format"] = request.response_format
        if request.stop:
            payload["stop"] = request.stop
        return payload

    def _parse_response(self, data: dict[str, Any], requested_model: str) -> CompletionResult:
        choices = data.get("choices") or []
        if not choices:
            raise ExternalServiceError("Провайдер вернул пустой ответ")

        choice = choices[0]
        message = choice.get("message", {})

        # Внутренние рассуждения модели сознательно игнорируются: они не
        # присваиваются ни одному полю доменного объекта.
        content = message.get("content") or ""

        return CompletionResult(
            content=content,
            tool_calls=self._parse_tool_calls(message.get("tool_calls") or []),
            usage=parse_usage(data.get("usage")),
            model=data.get("model") or requested_model,
            finish_reason=choice.get("finish_reason") or "stop",
        )

    @staticmethod
    def _parse_tool_calls(raw_calls: list[dict[str, Any]]) -> list[ToolCall]:
        calls: list[ToolCall] = []
        for raw in raw_calls:
            function = raw.get("function") or {}
            raw_arguments = function.get("arguments") or "{}"
            try:
                arguments = json.loads(raw_arguments)
            except json.JSONDecodeError:
                # Модель иногда возвращает невалидный JSON — не роняем запуск,
                # инструмент сам отвергнет некорректные аргументы.
                log.warning("tool_arguments_invalid_json", tool=function.get("name"))
                arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            calls.append(
                ToolCall(
                    id=raw.get("id") or "call_unknown",
                    name=function.get("name") or "",
                    arguments=arguments,
                )
            )
        return calls

    async def aclose(self) -> None:
        await self._client.aclose()


def parse_usage(raw: dict[str, Any] | None) -> Usage:
    """Разбирает блок usage ответа.

    RouterAI документирует счётчики в терминах `input_tokens`/`output_tokens`,
    а OpenAI-совместимый режим отдаёт те же значения как `prompt_tokens`/
    `completion_tokens`. Читаются оба написания: какое именно придёт, зависит
    от модели и апстрим-провайдера, и терять на этом учёт токенов нельзя.

    Стоимость (`cost`) в ответе не приходит, но если провайдер её всё же
    вернул — она берётся как есть: RouterAI считает в валюте баланса, рублях.
    """
    if not raw:
        return Usage()

    cost = raw.get("cost")
    details = raw.get("prompt_tokens_details") or raw.get("input_tokens_details") or {}

    return Usage(
        input_tokens=_token_count(raw, "prompt_tokens", "input_tokens"),
        output_tokens=_token_count(raw, "completion_tokens", "output_tokens"),
        cached_input_tokens=int(details.get("cached_tokens") or 0),
        cost_rub=float(cost) if isinstance(cost, (int, float)) else None,
    )


def _token_count(raw: dict[str, Any], *names: str) -> int:
    """Первый заполненный счётчик токенов из перечисленных написаний."""
    for name in names:
        value = raw.get(name)
        if value:
            return int(value)
    return 0


class _StreamAccumulator:
    """Сборка потокового ответа OpenAI-совместимого API.

    Собирает текст и постепенно приходящие аргументы вызовов инструментов
    (они приезжают по кускам и склеиваются по индексу).
    """

    def __init__(self, requested_model: str) -> None:
        self._model = requested_model
        self._content: list[str] = []
        self._tool_calls: dict[int, dict[str, Any]] = {}
        self._usage = Usage()
        self._finish_reason = "stop"

    def consume_line(self, line: str) -> str:
        """Обрабатывает строку SSE и возвращает текстовую дельту (если есть)."""
        line = line.strip()
        if not line or not line.startswith("data:"):
            return ""

        data = line[5:].strip()
        if data == "[DONE]":
            return ""

        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            return ""

        if usage := event.get("usage"):
            self._usage = parse_usage(usage)

        choices = event.get("choices") or []
        if not choices:
            return ""

        choice = choices[0]
        if reason := choice.get("finish_reason"):
            self._finish_reason = reason

        delta = choice.get("delta") or {}
        self._accumulate_tool_calls(delta.get("tool_calls") or [])

        # Поле с рассуждениями модели игнорируется — наружу оно не идёт.
        text = delta.get("content") or ""
        if text:
            self._content.append(text)
        return text

    def _accumulate_tool_calls(self, deltas: list[dict[str, Any]]) -> None:
        for item in deltas:
            index = int(item.get("index", 0))
            slot = self._tool_calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            if item_id := item.get("id"):
                slot["id"] = item_id
            function = item.get("function") or {}
            if name := function.get("name"):
                slot["name"] = name
            if arguments := function.get("arguments"):
                slot["arguments"] += arguments

    def build_result(self) -> CompletionResult:
        tool_calls: list[ToolCall] = []
        for index in sorted(self._tool_calls):
            slot = self._tool_calls[index]
            if not slot["name"]:
                continue
            try:
                arguments = json.loads(slot["arguments"] or "{}")
            except json.JSONDecodeError:
                log.warning("stream_tool_arguments_invalid", tool=slot["name"])
                arguments = {}
            tool_calls.append(
                ToolCall(
                    id=slot["id"] or f"call_{index}",
                    name=slot["name"],
                    arguments=arguments if isinstance(arguments, dict) else {},
                )
            )

        return CompletionResult(
            content="".join(self._content),
            tool_calls=tool_calls,
            usage=self._usage,
            model=self._model,
            finish_reason=self._finish_reason,
        )


class RouterAIEmbeddingProvider:
    """Провайдер эмбеддингов через RouterAI `/embeddings`.

    Используются тот же ключ и тот же адрес, что и для языковых моделей:
    отдельный сервис эмбеддингов не нужен.

    Ответ имеет формат OpenAI (`data[].embedding`, `data[].index`). Порядок
    элементов в ответе не гарантирован, поэтому сортируем по `index` — иначе
    векторы перепутаются местами с исходными фрагментами документа.
    """

    name = "routerai"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        dimensions: int,
        timeout_seconds: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("ROUTERAI_API_KEY не задан")
        self._model = model
        self.dimensions = dimensions
        self._client = build_api_client(
            base_url,
            timeout=timeout_seconds,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        try:
            response = await self._client.post(
                "/embeddings",
                json={"model": self._model, "input": texts, "encoding_format": "float"},
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Ошибка сервиса эмбеддингов") from exc

        if response.status_code >= 400:
            log.error("embedding_error", status=response.status_code, model=self._model)
            raise ExternalServiceError(f"Сервис эмбеддингов вернул ошибку {response.status_code}")

        vectors = parse_embeddings(response.json())
        if len(vectors) != len(texts):
            raise ExternalServiceError(
                "Сервис эмбеддингов вернул неполный ответ",
                details={"requested": len(texts), "received": len(vectors)},
            )
        return vectors

    async def aclose(self) -> None:
        await self._client.aclose()


def parse_embeddings(payload: dict[str, Any]) -> list[list[float]]:
    """Извлекает векторы из ответа, восстанавливая исходный порядок."""
    data = payload.get("data") or []
    ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
    return [item["embedding"] for item in ordered if "embedding" in item]
