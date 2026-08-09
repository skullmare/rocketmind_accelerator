"""DTO биллинга: баланс, потребление, платежи.

Все денежные величины уходят наружу числами с фиксированным округлением:
рубли — до копеек, доллары — до шести знаков (стоимость одного вызова модели
бывает меньше цента, и округление до центов показало бы ноль).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_serializer

from app.schemas.common import APIModel


def _rub(value: Decimal | float) -> float:
    return round(float(value), 2)


class BalanceOut(BaseModel):
    """Баланс компании."""

    amount_rub: float
    total_topped_up_rub: float
    total_spent_rub: float
    #: Текущий курс перевода стоимости моделей в рубли.
    usd_rub_rate: float


class UsageRecordOut(APIModel):
    """Один вызов: какой агент работал, сколько токенов и по какой цене."""

    id: uuid.UUID
    kind: str
    #: Идентификатор модели OpenRouter (или ключ инструмента).
    resource_key: str
    agent_key: str | None = None
    #: Название агента для интерфейса. Системный ключ пользователю не нужен:
    #: он видит команду по именам, а не по внутренним идентификаторам.
    agent_name: str | None = None
    run_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    input_tokens: int
    output_tokens: int
    input_price_per_1m: float
    output_price_per_1m: float
    cost_usd: float
    cost_rub: Decimal
    usd_rub_rate: float
    created_at: datetime

    @field_serializer("cost_rub")
    def _serialize_cost_rub(self, value: Decimal) -> float:
        # Стоимость одного вызова бывает долями копейки — округление до
        # копеек превратило бы весь список в нули.
        return round(float(value), 4)


class UsagePageOut(BaseModel):
    """Страница журнала потребления."""

    items: list[UsageRecordOut]
    total: int
    has_more: bool


class UsageSummaryOut(BaseModel):
    """Свод расходов за период."""

    days: int
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_rub: float
    runs: int
    messages: int


class UsageBreakdownOut(BaseModel):
    """Строка разбивки расходов — по агенту или по модели."""

    key: str
    #: Человекочитаемое имя: название агента или идентификатор модели.
    label: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_rub: float


class BalanceEntryOut(APIModel):
    """Движение по балансу."""

    id: uuid.UUID
    kind: str
    amount_rub: Decimal
    balance_after_rub: Decimal
    description: str
    run_id: uuid.UUID | None = None
    payment_id: uuid.UUID | None = None
    created_at: datetime

    @field_serializer("amount_rub", "balance_after_rub")
    def _serialize_money(self, value: Decimal) -> float:
        return round(float(value), 4)


class PersonalBalanceEntryOut(APIModel):
    """Движение по личному балансу пользователя."""

    id: uuid.UUID
    kind: str
    amount_rub: Decimal
    balance_after_rub: Decimal
    description: str
    created_at: datetime

    @field_serializer("amount_rub", "balance_after_rub")
    def _serialize_money(self, value: Decimal) -> float:
        return round(float(value), 2)


class PersonalBalanceOut(BaseModel):
    """Личный баланс пользователя вместе с журналом движений."""

    amount_rub: float
    entries: list[PersonalBalanceEntryOut]


class TransferIn(BaseModel):
    """Перевод с личного баланса на баланс компании."""

    amount_rub: Decimal = Field(gt=0, le=1_000_000)


class TransferOut(BaseModel):
    """Итог перевода: сколько ушло и что осталось с обеих сторон."""

    amount_rub: float
    personal_balance_rub: float
    company_balance_rub: float


class TopUpIn(BaseModel):
    """Запрос на пополнение баланса."""

    amount_rub: Decimal = Field(gt=0, le=1_000_000)
    #: Куда вернуть пользователя после оплаты; по умолчанию — раздел биллинга.
    return_url: str | None = Field(default=None, max_length=1024)


class PaymentOut(APIModel):
    """Платёж пополнения."""

    id: uuid.UUID
    amount_rub: Decimal
    status: str
    description: str
    confirmation_url: str | None = None
    credited_at: datetime | None = None
    created_at: datetime

    @field_serializer("amount_rub")
    def _serialize_amount(self, value: Decimal) -> float:
        return _rub(value)
