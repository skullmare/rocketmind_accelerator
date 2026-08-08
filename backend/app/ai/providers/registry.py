"""Реестр AI-провайдеров.

Здесь принимается решение, какая реализация обслуживает запрос. Добавление
нового провайдера (Anthropic напрямую, Yandex GPT, локальный vLLM) сводится
к регистрации фабрики — вызывающий код не меняется.
"""

from __future__ import annotations

from collections.abc import Callable

from app.ai.providers.base import EmbeddingProvider, LLMProvider
from app.ai.providers.openrouter import (
    OpenAICompatibleEmbeddingProvider,
    OpenRouterProvider,
)
from app.core.config import Settings

LLMFactory = Callable[[Settings], LLMProvider]
EmbeddingFactory = Callable[[Settings], EmbeddingProvider]


def _openrouter(settings: Settings) -> LLMProvider:
    return OpenRouterProvider(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.llm_request_timeout_seconds,
        app_url=settings.frontend_url,
        app_name=settings.app_name,
    )


def _openai_embeddings(settings: Settings) -> EmbeddingProvider:
    return OpenAICompatibleEmbeddingProvider(
        api_key=settings.embedding_api_key or settings.openrouter_api_key,
        base_url=settings.embedding_base_url,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )


LLM_PROVIDERS: dict[str, LLMFactory] = {"openrouter": _openrouter}
EMBEDDING_PROVIDERS: dict[str, EmbeddingFactory] = {"openai": _openai_embeddings}


def create_llm_provider(settings: Settings, provider: str = "openrouter") -> LLMProvider:
    factory = LLM_PROVIDERS.get(provider)
    if factory is None:
        raise ValueError(f"Неизвестный LLM-провайдер: {provider}")
    return factory(settings)


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    factory = EMBEDDING_PROVIDERS.get(settings.embedding_provider)
    if factory is None:
        raise ValueError(f"Неизвестный провайдер эмбеддингов: {settings.embedding_provider}")
    return factory(settings)
