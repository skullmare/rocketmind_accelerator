"""Каталог моделей RouterAI.

Список моделей и их цены публикует сам провайдер, поэтому вести их вручную
незачем: администратор выбирает модель из каталога, а цены приезжают вместе
с ней. Так прайс в системе не расходится с прайсом, по которому выставляет
счёт RouterAI.

Цены RouterAI публикует **в рублях** — в той же валюте, в которой ведётся
баланс компании, поэтому пересчёт по курсу нигде не нужен.

Каталог фильтруется: агенту нужна модель, которая принимает и возвращает
текст **и умеет вызывать инструменты**. Модели эмбеддингов, генерации
изображений и модели без tool calling в список не попадают — назначенный на
такую модель агент не смог бы работать.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.errors import ExternalServiceError
from app.core.logging import get_logger
from app.core.net import build_api_client

log = get_logger(__name__)

CATALOG_TIMEOUT_SECONDS = 30.0
#: Сколько каталог живёт в кэше: список моделей меняется днями, а не минутами.
CATALOG_TTL_SECONDS = 3600
CATALOG_CACHE_KEY = "routerai:models:agent-capable"

#: Параметр, наличие которого означает поддержку вызова инструментов.
TOOLS_PARAMETER = "tools"

#: Потолок ответа модели, когда провайдер его не публикует. RouterAI
#: возвращает только размер контекста, а просить у модели больше 8k токенов
#: за один вызов система всё равно не умеет.
DEFAULT_MAX_OUTPUT_TOKENS = 8_192

#: Размер контекста, когда провайдер его не указал.
DEFAULT_CONTEXT_WINDOW = 128_000


@dataclass(frozen=True, slots=True)
class CatalogModel:
    """Модель из каталога провайдера, пригодная для агента.

    Цены — рублёвые, за 1M токенов.
    """

    model_key: str
    display_name: str
    description: str
    input_price_per_1m: float
    output_price_per_1m: float
    context_window: int
    max_output_tokens: int
    supports_tools: bool
    supports_json_mode: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_key": self.model_key,
            "display_name": self.display_name,
            "description": self.description,
            "input_price_per_1m": self.input_price_per_1m,
            "output_price_per_1m": self.output_price_per_1m,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "supports_tools": self.supports_tools,
            "supports_json_mode": self.supports_json_mode,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CatalogModel:
        return cls(**data)


class RouterAICatalog:
    """Чтение каталога моделей RouterAI с кэшем в Redis."""

    def __init__(self, *, api_key: str, base_url: str, redis: Any | None = None) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._redis = redis

    async def list_agent_models(self, *, refresh: bool = False) -> list[CatalogModel]:
        """Модели, пригодные для агентов. Ответ провайдера кэшируется на час."""
        if not refresh:
            cached = await self._read_cache()
            if cached is not None:
                return cached

        models = agent_capable_models(await self._fetch())
        await self._write_cache(models)
        return models

    async def find(self, model_key: str) -> CatalogModel | None:
        """Модель каталога по идентификатору."""
        for model in await self.list_agent_models():
            if model.model_key == model_key:
                return model
        return None

    async def _fetch(self) -> list[dict[str, Any]]:
        """Запрашивает каталог у провайдера.

        Ключ API не обязателен для `/models`, но передаётся, если задан:
        так запрос учитывается в статистике приложения.
        """
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        client = build_api_client(self._base_url, timeout=CATALOG_TIMEOUT_SECONDS, headers=headers)
        try:
            response = await client.get("/models")
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Не удалось получить каталог моделей RouterAI") from exc
        finally:
            await client.aclose()

        if response.status_code >= 400:
            log.error("routerai_catalog_error", status=response.status_code)
            raise ExternalServiceError(f"Каталог моделей вернул ошибку {response.status_code}")
        return list((response.json() or {}).get("data") or [])

    async def _read_cache(self) -> list[CatalogModel] | None:
        if self._redis is None:
            return None
        try:
            raw = await self._redis.get(CATALOG_CACHE_KEY)
        except Exception as exc:  # noqa: BLE001 - кэш не критичен
            log.warning("catalog_cache_read_failed", error=str(exc))
            return None
        if not raw:
            return None
        try:
            return [CatalogModel.from_dict(item) for item in json.loads(raw)]
        except (json.JSONDecodeError, TypeError, ValueError):
            return None

    async def _write_cache(self, models: list[CatalogModel]) -> None:
        if self._redis is None:
            return
        try:
            await self._redis.set(
                CATALOG_CACHE_KEY,
                json.dumps([model.to_dict() for model in models]),
                ex=CATALOG_TTL_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001 - кэш не критичен
            log.warning("catalog_cache_write_failed", error=str(exc))


def agent_capable_models(raw_models: list[dict[str, Any]]) -> list[CatalogModel]:
    """Отбирает из каталога модели, на которых может работать агент."""
    models = [parse_catalog_model(raw) for raw in raw_models if is_agent_capable(raw)]
    return sorted(models, key=lambda model: model.display_name.lower())


def is_agent_capable(raw: dict[str, Any]) -> bool:
    """Проверяет пригодность модели для агента.

    Требования ровно три и все обязательные: текст на входе, текст на выходе
    и поддержка вызова инструментов. Без последнего агент не сможет ни
    искать в интернете, ни обращаться к базе знаний, ни делегировать работу.
    """
    architecture = raw.get("architecture") or {}
    input_modalities = set(architecture.get("input_modalities") or [])
    output_modalities = set(architecture.get("output_modalities") or [])
    supported = set(raw.get("supported_parameters") or [])

    return (
        bool(raw.get("id"))
        and "text" in input_modalities
        and "text" in output_modalities
        and TOOLS_PARAMETER in supported
    )


def parse_catalog_model(raw: dict[str, Any]) -> CatalogModel:
    """Переводит запись каталога в доменный объект.

    Цены RouterAI отдаёт в рублях за один токен — приводим их к принятому
    в системе виду «за 1M токенов». Потолок ответа провайдер не публикует,
    поэтому он выводится из размера контекста.
    """
    pricing = raw.get("pricing") or {}
    supported = set(raw.get("supported_parameters") or [])
    context = int(raw.get("context_length") or DEFAULT_CONTEXT_WINDOW)

    return CatalogModel(
        model_key=str(raw["id"]),
        display_name=str(raw.get("name") or raw["id"])[:200],
        description=str(raw.get("description") or "")[:2000],
        input_price_per_1m=_price_per_1m(pricing.get("prompt")),
        output_price_per_1m=_price_per_1m(pricing.get("completion")),
        context_window=context,
        max_output_tokens=min(context, DEFAULT_MAX_OUTPUT_TOKENS),
        supports_tools=TOOLS_PARAMETER in supported,
        supports_json_mode="response_format" in supported,
    )


def _price_per_1m(value: object) -> float:
    """Цена за 1M токенов из цены за токен. Неизвестная цена трактуется как 0.

    Значение приводится через строку: RouterAI отдаёт цену числом, но
    строковая запись прайса тоже встречается, а `float(str(...))` понимает обе.
    """
    try:
        return round(float(str(value)) * 1_000_000, 6)
    except (TypeError, ValueError):
        return 0.0
