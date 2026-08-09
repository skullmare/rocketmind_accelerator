"""Создание клиентов RouterAI.

Провайдер один — **RouterAI**: через него доступны и языковые модели всех
вендоров, и модели эмбеддингов. Поэтому реестра альтернативных реализаций
нет, а вся конфигурация внешнего AI сводится к одному ключу.

Абстракции `LLMProvider` и `EmbeddingProvider` сохранены: они задают контракт
и позволяют подменять реализацию в тестах.
"""

from __future__ import annotations

from app.ai.providers.base import EmbeddingProvider, LLMProvider
from app.ai.providers.routerai import RouterAIEmbeddingProvider, RouterAIProvider
from app.core.config import Settings


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Клиент языковых моделей."""
    return RouterAIProvider(
        api_key=settings.routerai_api_key,
        base_url=settings.routerai_base_url,
        timeout_seconds=settings.llm_request_timeout_seconds,
    )


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Клиент эмбеддингов для баз знаний."""
    return RouterAIEmbeddingProvider(
        api_key=settings.routerai_api_key,
        base_url=settings.routerai_base_url,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )
