"""Тесты контрактов админ-панели.

Каждый тест здесь закрывает конкретный сбой интерфейса: если схема снова
станет требовать лишние поля, форма перестанет сохраняться, и об этом должен
сообщить тест, а не пользователь.
"""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.schemas.admin import (
    AgentUpdateIn,
    AIModelImportIn,
    AIModelUpdateIn,
    KnowledgeBaseIn,
)

# --- Смена модели у агента --------------------------------------------------


def test_agent_model_can_be_reset_to_default() -> None:
    """Пункт «Модель по умолчанию» отправляет пустую строку.

    Регрессия: пустая строка не разбиралась как UUID, запрос падал с 422,
    и сменить модель агента было невозможно.
    """
    payload = AgentUpdateIn(model_id="").model_dump(exclude_unset=True)
    assert payload == {"model_id": None}


def test_agent_model_accepts_uuid() -> None:
    model_id = uuid.uuid4()
    payload = AgentUpdateIn(model_id=str(model_id)).model_dump(exclude_unset=True)
    assert payload == {"model_id": model_id}


def test_agent_update_sends_only_changed_fields() -> None:
    """Форма шлёт только изменённые поля — остальные не должны затираться."""
    payload = AgentUpdateIn(temperature=0.9).model_dump(exclude_unset=True)
    assert payload == {"temperature": 0.9}


def test_agent_update_rejects_unknown_fields() -> None:
    """Опечатка в имени поля должна быть заметна сразу, а не молча игнорироваться."""
    with pytest.raises(ValidationError):
        AgentUpdateIn(temperatur=0.9)  # type: ignore[call-arg]


# --- Модель по умолчанию ----------------------------------------------------


def test_model_can_be_made_default_alone() -> None:
    """Кнопка «Назначить по умолчанию» шлёт один флаг.

    Регрессия: обновление шло схемой создания, которая требует `model_key`
    и `display_name`, поэтому кнопка возвращала 422 и не работала.
    """
    payload = AIModelUpdateIn(is_default=True).model_dump(exclude_unset=True)
    assert payload == {"is_default": True}


def test_model_import_needs_only_catalog_key() -> None:
    """Форма добавления модели убрана: подключение идёт по ключу каталога.

    Название, цены и лимиты приезжают из каталога OpenRouter, поэтому
    администратору нечего вводить руками и негде ошибиться в цене.
    """
    assert AIModelImportIn(model_key="openai/gpt-4.1-mini").model_key == "openai/gpt-4.1-mini"

    with pytest.raises(ValidationError):
        AIModelImportIn(model_key="")


# --- Базы знаний ------------------------------------------------------------


def test_knowledge_base_slug_is_optional() -> None:
    """Базу знаний можно создать, указав только название.

    Регрессия: обязательный slug с латинским паттерном отклонял русское
    название, и создать базу знаний из интерфейса не получалось.
    """
    payload = KnowledgeBaseIn(name="Методологии продаж")
    assert payload.slug is None
    assert payload.chunk_size > 0


def test_knowledge_base_accepts_explicit_slug() -> None:
    assert KnowledgeBaseIn(name="Финансы", slug="finance").slug == "finance"


def test_knowledge_base_requires_name() -> None:
    with pytest.raises(ValidationError):
        KnowledgeBaseIn(name="")
