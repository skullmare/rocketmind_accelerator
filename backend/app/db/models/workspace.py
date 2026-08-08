"""Компании, участники и проекты — контур изоляции данных.

`company_id` — главный ключ изоляции: любой пользовательский ресурс принадлежит
компании, и любой запрос обязан фильтроваться по ней.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import CompanyRole, ProjectStatus


class Company(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Компания пользователя — арендатор (tenant) системы."""

    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    industry: Mapped[str | None] = mapped_column(String(120))
    website: Mapped[str | None] = mapped_column(String(512))
    size: Mapped[str | None] = mapped_column(String(64))
    stage: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    # Дополнительный бизнес-контекст, который передаётся агентам.
    context: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )

    members: Mapped[list[CompanyMember]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    projects: Mapped[list[Project]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )


class CompanyMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Членство пользователя в компании с ролью (RBAC уровня компании)."""

    __tablename__ = "company_members"
    __table_args__ = (
        UniqueConstraint("company_id", "user_id", name="uq_company_members_company_user"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(32), default=CompanyRole.owner, nullable=False)
    # Должность пользователя в компании — часть бизнес-контекста для агентов.
    position: Mapped[str | None] = mapped_column(String(200))

    company: Mapped[Company] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")  # noqa: F821


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Проект — рабочее пространство, внутри которого запускаются AI-workflow."""

    __tablename__ = "projects"

    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    goal: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default=ProjectStatus.active, nullable=False)
    context: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    company: Mapped[Company] = relationship(back_populates="projects")
