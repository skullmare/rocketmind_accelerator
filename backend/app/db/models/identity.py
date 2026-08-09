"""Пользователи, аутентификация, роли администрирования и сессии."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import OtpPurpose


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Пользователь платформы.

    Пароля нет: вход по одноразовому коду на email (passwordless).
    Это убирает целый класс рисков — утечки паролей, брутфорс, переиспользование.
    """

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    full_name: Mapped[str | None] = mapped_column(String(200))
    # Свободный рассказ пользователя о себе — попадает в контекст агентов.
    about: Mapped[str | None] = mapped_column(Text)
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    locale: Mapped[str] = mapped_column(String(8), default="ru", nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Признак системного администратора: держателя роли с полным набором прав.
    # Права проверяются по ролям (`user_roles`), а этот флаг — производная
    # отметка для мест, где нужен именно полный доступ, и для JWT-клейма.
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    memberships: Mapped[list[CompanyMember]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
    role_links: Mapped[list[UserRole]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="UserRole.user_id",
    )


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Роль администрирования — именованный набор прав.

    Роли — данные, а не код: администратор собирает их в интерфейсе из
    списка прав (`app/core/permissions.py`). Права хранятся списком строк
    в JSONB, а не отдельной таблицей связей: набор прав всегда читается и
    записывается целиком, а join ради десятка значений ничего не даёт.

    Системная роль (`is_system`) защищена от изменения и удаления: она
    единственная гарантированно содержит полный набор прав, и без неё
    систему можно было бы оставить без администратора.
    """

    __tablename__ = "roles"

    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    #: Список прав вида `agents.manage`. Неизвестные значения игнорируются
    #: при проверке — см. `parse_permissions`.
    permissions: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user_links: Mapped[list[UserRole]] = relationship(
        back_populates="role", cascade="all, delete-orphan"
    )


class UserRole(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Выданная пользователю роль.

    Ролей у пользователя может быть несколько: права складываются
    объединением. Это дешевле, чем плодить роли на каждое сочетание
    разделов.
    """

    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_role"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), index=True
    )
    #: Кто выдал роль. Ссылка обнуляется вместе с удалением того администратора:
    #: сама выдача роли при этом остаётся в силе.
    granted_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    user: Mapped[User] = relationship(back_populates="role_links", foreign_keys=[user_id])
    role: Mapped[Role] = relationship(back_populates="user_links")


class AuthCode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Одноразовый код подтверждения email.

    Хранится только argon2-хеш кода. Количество попыток ограничено,
    код одноразовый (`consumed_at`).
    """

    __tablename__ = "auth_codes"
    __table_args__ = (Index("ix_auth_codes_email_purpose", "email", "purpose"),)

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), default=OtpPurpose.login, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request_ip: Mapped[str | None] = mapped_column(String(64))


class UserSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Сессия пользователя = один refresh-токен.

    Позволяет отзывать доступ по устройствам и реализовать ротацию refresh-токенов.
    """

    __tablename__ = "user_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    refresh_token_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(512))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None
