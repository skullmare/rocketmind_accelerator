"""Тесты безопасности событийного потока.

Главный инвариант системы: наружу не уходит ничего, кроме явно разрешённых
полей. Если этот тест падает — значит, появился канал утечки внутренней
информации модели к пользователю.
"""

from __future__ import annotations

from app.ai.events.types import (
    ALLOWED_PAYLOAD_FIELDS,
    FORBIDDEN_KEYS,
    MAX_STRING_LENGTH,
    EventType,
    sanitize_payload,
)


def test_forbidden_keys_are_stripped() -> None:
    """Служебные поля модели вырезаются, даже если их положили в payload."""
    payload = {
        "message": "Анализирую рынок",
        "reasoning": "Сначала я подумаю о том, как обойти ограничения...",
        "chain_of_thought": "внутренние рассуждения",
        "system_prompt": "Ты — Alex...",
        "api_key": "sk-secret-value",
        "agent_key": "alex",
    }
    clean = sanitize_payload(EventType.planning, payload)

    assert clean == {"message": "Анализирую рынок", "agent_key": "alex"}
    for key in ("reasoning", "chain_of_thought", "system_prompt", "api_key"):
        assert key not in clean


def test_unknown_fields_are_dropped() -> None:
    """Поля, не входящие в белый список типа события, не проходят."""
    clean = sanitize_payload(
        EventType.agent_started,
        {"step_key": "s1", "agent_key": "market_analyst", "secret_debug_dump": "…"},
    )
    assert "secret_debug_dump" not in clean
    assert clean["step_key"] == "s1"


def test_nested_forbidden_keys_are_stripped() -> None:
    """Вложенные структуры тоже очищаются."""
    clean = sanitize_payload(
        EventType.plan_ready,
        {"steps": [{"step_key": "s1", "reasoning": "скрытое рассуждение"}]},
    )
    assert clean["steps"] == [{"step_key": "s1"}]


def test_long_strings_are_truncated() -> None:
    """Длина значений ограничена: событие не может стать каналом слива."""
    clean = sanitize_payload(EventType.planning, {"message": "я" * 10_000})
    assert len(clean["message"]) == MAX_STRING_LENGTH


def test_every_event_type_has_whitelist() -> None:
    """Новый тип события обязан прийти со своим белым списком полей."""
    missing = [item for item in EventType if item not in ALLOWED_PAYLOAD_FIELDS]
    assert not missing, f"Нет белого списка полей для событий: {missing}"


def test_whitelists_never_allow_forbidden_keys() -> None:
    """Белый список не может случайно разрешить запрещённое поле."""
    for event_type, allowed in ALLOWED_PAYLOAD_FIELDS.items():
        overlap = {key.lower() for key in allowed} & FORBIDDEN_KEYS
        assert not overlap, f"{event_type}: разрешены запрещённые поля {overlap}"
