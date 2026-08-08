"""Общие DTO."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class APIModel(BaseModel):
    """Базовая модель API: читает данные напрямую из ORM-объектов."""

    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """Страница результатов."""

    items: list[T]
    total: int | None = None
    has_more: bool = False


class OkResponse(BaseModel):
    ok: bool = True
    message: str | None = None
