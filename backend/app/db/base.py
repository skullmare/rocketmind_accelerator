"""Базовый класс ORM и общие миксины.

Все таблицы используют UUID-первичные ключи (безопасно для публичных URL,
не раскрывают объёмы) и хранят время в UTC.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Единая схема именования ограничений — иначе Alembic генерирует нестабильные имена.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    # Значения, которые вычисляет БД (`server_default`, `onupdate`), забираются
    # сразу через RETURNING. Без этого после UPDATE атрибут остаётся
    # «просроченным», и первое же обращение к нему из синхронного кода
    # (например, при сборке Pydantic-DTO ответа) пытается сходить в БД вне
    # greenlet-контекста и падает с MissingGreenlet.
    __mapper_args__ = {"eager_defaults": True}


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
