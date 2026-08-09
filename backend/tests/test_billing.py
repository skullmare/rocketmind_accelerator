"""Тесты биллинга: расчёт стоимости, каталог моделей, приём платежей.

Проверяется то, что нельзя починить постфактум: неверно посчитанная
стоимость превращается в неверный счёт, а доверие к телу уведомления
платёжного провайдера — в бесплатное пополнение баланса.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.ai.providers.catalog import (
    agent_capable_models,
    is_agent_capable,
    parse_catalog_model,
)
from app.billing.pricing import TokenPrices, rub_to_usd, usd_to_rub
from app.billing.yookassa import extract_payment_id, parse_payment
from app.core.errors import ValidationError
from app.schemas.billing import TopUpIn

# --- Стоимость токенов ------------------------------------------------------


def test_cost_is_counted_per_million_tokens() -> None:
    prices = TokenPrices(input_per_1m=3.0, output_per_1m=15.0)
    assert prices.cost_usd(1_000_000, 100_000) == pytest.approx(3.0 + 1.5)


def test_cost_of_free_model_is_zero() -> None:
    assert TokenPrices(0.0, 0.0).cost_usd(500_000, 500_000) == 0.0


def test_cost_converts_to_rubles_by_configured_rate() -> None:
    """Курс задаётся настройкой: одна и та же работа стоит одинаково весь день."""
    assert usd_to_rub(0.5, rate=100.0) == Decimal("50.0000")


def test_tiny_call_is_not_rounded_away() -> None:
    """Вызов дешевле копейки должен списываться, а не пропадать.

    Регрессия-предохранитель: округление до копеек обнулило бы стоимость
    коротких служебных вызовов, и работа стала бы частично бесплатной.
    """
    amount = usd_to_rub(0.000_02, rate=100.0)
    assert amount > Decimal("0")
    assert amount == Decimal("0.0020")


def test_zero_or_negative_cost_gives_zero_rubles() -> None:
    assert usd_to_rub(0.0, rate=100.0) == Decimal("0")
    assert usd_to_rub(-1.0, rate=100.0) == Decimal("0")


def test_balance_converts_back_to_budget_in_usd() -> None:
    """Бюджет хода выражен в долларах, а баланс — в рублях."""
    assert rub_to_usd(Decimal("1000"), rate=100.0) == pytest.approx(10.0)


def test_unset_rate_does_not_produce_infinite_budget() -> None:
    assert rub_to_usd(Decimal("1000"), rate=0.0) == 0.0


# --- Каталог моделей OpenRouter ---------------------------------------------


def _catalog_entry(**overrides: object) -> dict:
    entry = {
        "id": "openai/gpt-4.1-mini",
        "name": "GPT-4.1 mini",
        "description": "Быстрая модель",
        "context_length": 128_000,
        "pricing": {"prompt": "0.0000004", "completion": "0.0000016"},
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "supported_parameters": ["tools", "response_format", "temperature"],
        "top_provider": {"max_completion_tokens": 16_384},
    }
    entry.update(overrides)
    return entry


def test_model_without_tool_calling_is_not_offered() -> None:
    """Агент без инструментов не работает — такая модель в списке не нужна."""
    assert not is_agent_capable(_catalog_entry(supported_parameters=["temperature"]))


def test_embedding_model_is_not_offered() -> None:
    entry = _catalog_entry(
        architecture={"input_modalities": ["text"], "output_modalities": ["embedding"]},
        supported_parameters=[],
    )
    assert not is_agent_capable(entry)


def test_image_only_model_is_not_offered() -> None:
    entry = _catalog_entry(
        architecture={"input_modalities": ["image"], "output_modalities": ["image"]}
    )
    assert not is_agent_capable(entry)


def test_text_model_with_tools_is_offered() -> None:
    assert is_agent_capable(_catalog_entry())


def test_catalog_prices_are_converted_to_price_per_million() -> None:
    """OpenRouter публикует цену за один токен, система хранит за 1M."""
    model = parse_catalog_model(_catalog_entry())
    assert model.input_price_per_1m == pytest.approx(0.4)
    assert model.output_price_per_1m == pytest.approx(1.6)


def test_catalog_model_without_price_is_free() -> None:
    model = parse_catalog_model(_catalog_entry(pricing={}))
    assert model.input_price_per_1m == 0.0
    assert model.output_price_per_1m == 0.0


def test_catalog_is_filtered_and_sorted_by_name() -> None:
    raw = [
        _catalog_entry(id="z/model", name="Zeta"),
        _catalog_entry(id="a/model", name="Alpha"),
        _catalog_entry(id="n/no-tools", name="Nope", supported_parameters=[]),
    ]
    models = agent_capable_models(raw)
    assert [model.display_name for model in models] == ["Alpha", "Zeta"]


# --- Платежи ----------------------------------------------------------------


def test_only_payment_id_is_taken_from_notification() -> None:
    """Из уведомления берётся идентификатор, а не сумма и статус.

    Иначе поддельное уведомление «оплачено на миллион» пополнило бы баланс
    без единого рубля от провайдера.
    """
    notification = {
        "event": "payment.succeeded",
        "object": {"id": "2f0-abc", "status": "succeeded", "amount": {"value": "1000000.00"}},
    }
    assert extract_payment_id(notification) == "2f0-abc"


def test_notification_without_payment_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        extract_payment_id({"event": "payment.succeeded", "object": {}})


def test_payment_response_is_parsed() -> None:
    payment = parse_payment(
        {
            "id": "2f0-abc",
            "status": "pending",
            "amount": {"value": "500.00", "currency": "RUB"},
            "confirmation": {"confirmation_url": "https://yoomoney.ru/checkout"},
        }
    )
    assert payment.amount_rub == Decimal("500.00")
    assert payment.confirmation_url == "https://yoomoney.ru/checkout"
    assert not payment.is_succeeded


def test_topup_amount_must_be_positive() -> None:
    from pydantic import ValidationError as PydanticValidationError

    with pytest.raises(PydanticValidationError):
        TopUpIn(amount_rub=Decimal("0"))
