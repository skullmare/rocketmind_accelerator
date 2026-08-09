"""Биллинг: баланс компании, движения по нему, платежи и учёт потребления.

Модель денег в системе простая и осознанно выбранная вместо тарифов:

  * у каждой компании есть **баланс в рублях** — единственный источник правды
    о том, сколько работы она может себе позволить;
  * каждый вызов модели порождает запись потребления (`usage_records`) и
    списание с баланса (`balance_entries`) — одна запись на одно движение;
  * пополнение приходит платежом ЮKassa, который тоже становится движением.

Деньги хранятся в `Numeric`, а не в `float`: баланс складывается из тысяч
мелких списаний, и накопленная ошибка двоичной арифметики здесь недопустима.
Стоимость в USD остаётся `float` — это аналитическая величина, приходящая от
провайдера, а не сумма, которая двигается по счёту.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Float, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import BalanceEntryKind, PaymentStatus, UsageKind

#: Точность денежных колонок: рублей хватает двух знаков, но списание за один
#: вызов модели бывает долями копейки — храним четыре, округляя только вывод.
MONEY = Numeric(16, 4)


class CompanyBalance(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Рублёвый баланс компании.

    Отдельная таблица, а не колонка в `companies`: баланс меняется на каждом
    вызове модели, и блокировать строку компании (её читает каждый запрос)
    ради списания не нужно.
    """

    __tablename__ = "company_balances"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    amount_rub: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    #: Сколько всего пополнено и списано за всё время — для отчётности.
    total_topped_up_rub: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0"), nullable=False
    )
    total_spent_rub: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)


class BalanceEntry(UUIDPrimaryKeyMixin, Base):
    """Движение по балансу: пополнение, списание, возврат, корректировка.

    Журнал неизменяем: баланс всегда можно пересобрать сложением движений,
    а расхождение с `company_balances` означает ошибку и видно сразу.
    """

    __tablename__ = "balance_entries"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32), default=BalanceEntryKind.charge, nullable=False)
    #: Сумма со знаком: пополнение положительное, списание отрицательное.
    amount_rub: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    balance_after_rub: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)

    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL")
    )
    usage_record_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("usage_records.id", ondelete="SET NULL")
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payments.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class UserBalance(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Личный рублёвый баланс пользователя.

    Нужен там, где деньги пережили компанию: при удалении компании остаток
    нельзя ни сжечь, ни вернуть платежом — он переходит владельцу и оттуда
    может уйти на баланс любой другой его компании.
    """

    __tablename__ = "user_balances"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    amount_rub: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)


class UserBalanceEntry(UUIDPrimaryKeyMixin, Base):
    """Движение по личному балансу пользователя.

    Компания здесь названа текстом, а не внешним ключом: движение приходит
    как раз в момент её удаления, и ссылка всё равно осталась бы битой,
    а журнал должен оставаться неизменяемым.
    """

    __tablename__ = "user_balance_entries"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(
        String(32), default=BalanceEntryKind.transfer_in, nullable=False
    )
    #: Сумма со знаком: зачисление положительное, списание отрицательное.
    amount_rub: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    balance_after_rub: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class Payment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Пополнение баланса через ЮKassa.

    `external_id` — идентификатор платежа у провайдера; он же ключ
    идемпотентности при зачислении: одно уведомление зачисляет деньги один раз.
    """

    __tablename__ = "payments"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(String(32), default="yookassa", nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(120), unique=True, index=True)
    amount_rub: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=PaymentStatus.pending, nullable=False)
    description: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    confirmation_url: Mapped[str | None] = mapped_column(Text)
    #: Момент зачисления на баланс. Заполнен ⇒ деньги уже зачислены.
    credited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class UsageRecord(UUIDPrimaryKeyMixin, Base):
    """Атомарная запись потребления: один вызов модели, эмбеддинг или инструмент.

    Цены модели сохраняются вместе с записью: прайс OpenRouter меняется, а
    выставленный счёт меняться не должен — иначе история расходов «поплывёт»
    при следующей синхронизации каталога.
    """

    __tablename__ = "usage_records"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32), default=UsageKind.llm, nullable=False)
    #: Идентификатор модели OpenRouter или ключ инструмента.
    resource_key: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_key: Mapped[str | None] = mapped_column(String(64))

    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    units: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    #: Цены за 1M токенов на момент вызова (USD).
    input_price_per_1m: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    output_price_per_1m: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    #: Курс, по которому стоимость переведена в рубли.
    usd_rub_rate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cost_rub: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
