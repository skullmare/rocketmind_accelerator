"""Создание клиентов внешних AI-сервисов.

Провайдер языковых моделей один — **OpenRouter**: через него доступны модели
всех вендоров, поэтому держать реестр альтернативных реализаций незачем.
Абстракция `LLMProvider` при этом сохранена: она задаёт контракт (и позволяет
подменять провайдера в тестах), но выбор реализации здесь прямой, без
таблицы фабрик под несуществующие варианты.

Эмбеддинги — отдельная история: OpenRouter не предоставляет `/embeddings`,
поэтому векторный поиск работает через OpenAI-совместимый endpoint, адрес
которого задаётся в `EMBEDDING_BASE_URL`.
"""

from __future__ import annotations

from app.ai.providers.base import EmbeddingProvider, LLMProvider
from app.ai.providers.openrouter import (
    OpenAICompatibleEmbeddingProvider,
    OpenRouterProvider,
)
from app.core.config import Settings


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Клиент языковых моделей (OpenRouter)."""
    return OpenRouterProvider(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.llm_request_timeout_seconds,
        app_url=settings.frontend_url,
        app_name=settings.app_name,
    )


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Клиент эмбеддингов для баз знаний."""
    return OpenAICompatibleEmbeddingProvider(
        api_key=settings.embedding_api_key,
        base_url=settings.embedding_base_url,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )
