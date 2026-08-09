"""Запись действий в журнал аудита.

Аудит пишется для всего, что меняет доступ, конфигурацию AI или данные
компании. Журнал неизменяем: приложение только добавляет записи.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


class AuditAction:
    """Константы действий — чтобы не разъезжались строки по кодовой базе."""

    login_requested = "auth.login_requested"
    login_succeeded = "auth.login_succeeded"
    login_failed = "auth.login_failed"
    logout = "auth.logout"

    company_created = "company.created"
    company_updated = "company.updated"
    company_deleted = "company.deleted"
    member_invited = "company.member_invited"
    member_role_changed = "company.member_role_changed"
    member_removed = "company.member_removed"

    project_created = "project.created"
    project_updated = "project.updated"
    project_archived = "project.archived"
    project_deleted = "project.deleted"

    message_sent = "chat.message_sent"
    run_started = "run.started"
    run_cancelled = "run.cancelled"

    balance_topup_started = "billing.topup_started"
    balance_credited = "billing.balance_credited"
    balance_transferred = "billing.balance_transferred"

    file_uploaded = "file.uploaded"
    file_downloaded = "file.downloaded"
    file_deleted = "file.deleted"

    agent_created = "admin.agent_created"
    agent_updated = "admin.agent_updated"
    agent_deleted = "admin.agent_deleted"
    tool_created = "admin.tool_created"
    tool_updated = "admin.tool_updated"
    tool_deleted = "admin.tool_deleted"
    model_created = "admin.model_created"
    model_updated = "admin.model_updated"
    model_deleted = "admin.model_deleted"
    knowledge_created = "admin.knowledge_created"
    knowledge_deleted = "admin.knowledge_deleted"
    document_uploaded = "admin.document_uploaded"
    document_deleted = "admin.document_deleted"
    secret_updated = "admin.secret_updated"
    model_imported = "admin.model_imported"

    role_created = "admin.role_created"
    role_updated = "admin.role_updated"
    role_deleted = "admin.role_deleted"
    user_roles_changed = "admin.user_roles_changed"
    user_active_changed = "admin.user_active_changed"
    user_balance_credited = "admin.user_balance_credited"

    guardrail_triggered = "security.guardrail_triggered"


class AuditService:
    """Ведение журнала аудита."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        action: str,
        *,
        actor_user_id: UUID | None = None,
        company_id: UUID | None = None,
        target_type: str | None = None,
        target_id: str | UUID | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Добавляет запись в журнал."""
        self._session.add(
            AuditLog(
                actor_user_id=actor_user_id,
                company_id=company_id,
                action=action,
                target_type=target_type,
                target_id=str(target_id) if target_id else None,
                ip_address=ip_address,
                user_agent=(user_agent or "")[:512] or None,
                payload=payload or {},
                created_at=datetime.now(UTC),
            )
        )
        await self._session.flush()

    async def list_for_company(
        self, company_id: UUID, *, limit: int = 100, offset: int = 0
    ) -> list[AuditLog]:
        rows = await self._session.execute(
            select(AuditLog)
            .where(AuditLog.company_id == company_id)
            .order_by(desc(AuditLog.created_at))
            .limit(limit)
            .offset(offset)
        )
        return list(rows.scalars())

    async def list_platform(
        self, *, limit: int = 50, offset: int = 0, action: str | None = None
    ) -> tuple[list[AuditLog], int]:
        """Страница журнала платформы и общее количество записей.

        Общее количество нужно интерфейсу, чтобы показать пагинацию: без него
        нельзя отличить «записи кончились» от «страница просто короткая».
        """
        conditions = []
        if action:
            conditions.append(AuditLog.action.startswith(action))

        total = await self._session.scalar(select(func.count(AuditLog.id)).where(*conditions))
        rows = await self._session.execute(
            select(AuditLog)
            .where(*conditions)
            .order_by(desc(AuditLog.created_at))
            .limit(min(limit, 200))
            .offset(offset)
        )
        return list(rows.scalars()), int(total or 0)
