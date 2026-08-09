"""Создание клиентов OpenRouter.

Провайдер один — **OpenRouter**: через него доступны и языковые модели всех
вендоров, и модели эмбеддингов. Поэтому реестра альтернативных реализаций
нет, а вся конфигурация внешнего AI сводится к одному ключу.

Абстракции `LLMProvider` и `EmbeddingProvider` сохранены: они задают контракт
и позволяют подменять реализацию в тестах.
"""

from __future__ import annotations

from app.ai.providers.base import EmbeddingProvider, LLMProvider
from app.ai.providers.openrouter import OpenRouterEmbeddingProvider, OpenRouterProvider
from app.core.config import Settings


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Клиент языковых моделей."""
    return OpenRouterProvider(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.llm_request_timeout_seconds,
        app_url=settings.frontend_url,
        app_name=settings.app_name,
    )


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Клиент эмбеддингов для баз знаний."""
    return OpenRouterEmbeddingProvider(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )
