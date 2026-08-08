"""Биллинг и учёт потребления.

Модуль намеренно отделён от бизнес-логики: сейчас платёжной системы нет,
есть только тарифные планы, лимиты и точный учёт потребления. Подключение
провайдера платежей сведётся к добавлению адаптера и полей внешних id.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import PlanTier, SubscriptionStatus, UsageKind


class Subscription(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Тарифный план компании и текущий расчётный период."""

    __tablename__ = "subscriptions"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    plan: Mapped[str] = mapped_column(String(32), default=PlanTier.free, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=SubscriptionStatus.active, nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Индивидуальные лимиты (Enterprise-договорённости) поверх лимитов плана.
    limits_override: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # Идентификаторы будущего платёжного провайдера.
    external_customer_id: Mapped[str | None] = mapped_column(String(120))
    external_subscription_id: Mapped[str | None] = mapped_column(String(120))


class UsageRecord(UUIDPrimaryKeyMixin, Base):
    """Атомарная запись потребления: один LLM-вызов, эмбеддинг или вызов инструмента."""

    __tablename__ = "usage_records"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32), default=UsageKind.llm, nullable=False)
    resource_key: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_key: Mapped[str | None] = mapped_column(String(64))

    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    units: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
