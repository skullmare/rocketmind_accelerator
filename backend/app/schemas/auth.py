"""DTO аутентификации и профиля пользователя."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import APIModel


class RequestCodeIn(BaseModel):
    email: EmailStr


class VerifyCodeIn(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=10)


class UserOut(APIModel):
    id: uuid.UUID
    email: str
    full_name: str | None = None
    about: str | None = None
    avatar_url: str | None = None
    locale: str = "ru"
    #: Держит системную роль — полный доступ к администрированию.
    is_platform_admin: bool = False
    #: Права администрирования, выданные ролями пользователя. Интерфейс
    #: показывает только те разделы админки, которые ими покрыты; настоящая
    #: проверка всё равно выполняется на каждом маршруте API.
    permissions: list[str] = Field(default_factory=list)
    onboarding_completed: bool = False
    created_at: datetime


class SessionOut(BaseModel):
    """Ответ после успешного входа.

    Токены передаются httpOnly-куками; в теле возвращается только профиль
    и признак первой регистрации — чтобы фронтенд повёл пользователя
    в онбординг.
    """

    user: UserOut
    is_new_user: bool = False


class UpdateProfileIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    about: str | None = Field(default=None, max_length=5000)
    locale: str | None = Field(default=None, max_length=8)
