"""Авторизация: проверка доступа к компании, проекту и ресурсам.

Единственное место, где принимаются решения о доступе. Правило простое:
любой ресурс принадлежит компании, и попасть к нему можно, только будучи её
участником с достаточной ролью.

Иерархия ролей: viewer < member < admin < owner.

Отдельно живёт доступ к администрированию платформы. Он выдаётся ролями
(`roles` + `user_roles`), а роль — набор прав из `app/core/permissions.py`.
Доступ к админ-панели НЕ даёт доступа к данным компаний: разделение
намеренное — администратор настраивает инфраструктуру, а не читает чужие
проекты.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.core.permissions import (
    PERMISSION_LABELS,
    Permission,
    parse_permissions,
)
from app.db.models import (
    Company,
    CompanyMember,
    CompanyRole,
    Project,
    Role,
    Run,
    StoredFile,
    User,
    UserRole,
)
from app.db.models.enums import ROLE_ORDER


@dataclass(frozen=True, slots=True)
class CompanyAccess:
    """Подтверждённый доступ пользователя к компании."""

    user: User
    company: Company
    role: CompanyRole

    def require(self, minimum: CompanyRole) -> None:
        """Проверяет, что роль не ниже требуемой."""
        if ROLE_ORDER[self.role] < ROLE_ORDER[minimum]:
            raise PermissionDenied(
                f"Требуется роль не ниже «{minimum.value}»",
                details={"your_role": self.role.value},
            )

    @property
    def can_manage_members(self) -> bool:
        return ROLE_ORDER[self.role] >= ROLE_ORDER[CompanyRole.admin]

    @property
    def can_write(self) -> bool:
        return ROLE_ORDER[self.role] >= ROLE_ORDER[CompanyRole.member]


class AccessService:
    """Проверки прав доступа."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def company_access(self, user: User, company_id: UUID) -> CompanyAccess:
        """Подтверждает членство пользователя в компании."""
        result = await self._session.execute(
            select(CompanyMember, Company)
            .join(Company, Company.id == CompanyMember.company_id)
            .where(
                CompanyMember.company_id == company_id,
                CompanyMember.user_id == user.id,
            )
        )
        row = result.first()
        if row is None:
            # Не раскрываем существование чужой компании.
            raise NotFound("Компания не найдена")

        membership, company = row
        return CompanyAccess(user=user, company=company, role=CompanyRole(membership.role))

    async def project_access(
        self, user: User, project_id: UUID, *, minimum: CompanyRole = CompanyRole.viewer
    ) -> tuple[Project, CompanyAccess]:
        """Подтверждает доступ к проекту через компанию-владельца."""
        project = await self._session.get(Project, project_id)
        if project is None:
            raise NotFound("Проект не найден")

        access = await self.company_access(user, project.company_id)
        access.require(minimum)
        return project, access

    async def run_access(self, user: User, run_id: UUID) -> tuple[Run, CompanyAccess]:
        """Подтверждает доступ к запуску (ходу диалога)."""
        run = await self._session.get(Run, run_id)
        if run is None:
            raise NotFound("Запуск не найден")

        access = await self.company_access(user, run.company_id)
        return run, access

    async def file_access(
        self, user: User, file_id: UUID, *, minimum: CompanyRole = CompanyRole.viewer
    ) -> tuple[StoredFile, CompanyAccess]:
        """Подтверждает доступ к файлу."""
        stored = await self._session.get(StoredFile, file_id)
        # Файл платформы (документ глобальной базы знаний) не принадлежит ни
        # одной компании — значит, и доступа через компанию к нему нет.
        if stored is None or stored.company_id is None:
            raise NotFound("Файл не найден")

        access = await self.company_access(user, stored.company_id)
        access.require(minimum)
        return stored, access

    # --- Администрирование платформы ---------------------------------------

    async def permissions_for(self, user: User) -> frozenset[Permission]:
        """Права пользователя — объединение прав всех выданных ему ролей.

        Единственный источник правды о доступе к админ-панели. Флаг
        `is_platform_admin` здесь не участвует: он производный от системной
        роли, и проверять его отдельно значило бы завести второй механизм
        доступа, который рано или поздно разойдётся с первым.
        """
        rows = await self._session.execute(
            select(Role.permissions)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id)
        )
        granted: set[Permission] = set()
        for values in rows.scalars():
            granted.update(parse_permissions(values or []))
        return frozenset(granted)

    async def require_permission(self, user: User, permission: Permission) -> None:
        """Требует конкретное право администрирования."""
        if permission not in await self.permissions_for(user):
            raise PermissionDenied(
                f"Требуется право «{PERMISSION_LABELS[permission]}»",
                details={"permission": permission.value},
            )

    async def require_any_of(self, user: User, *permissions: Permission) -> None:
        """Требует хотя бы одно из перечисленных прав.

        Нужно там, где один ресурс обслуживает два раздела: список
        пользователей читают и «Пользователи», и «Балансы».
        """
        granted = await self.permissions_for(user)
        if granted.isdisjoint(permissions):
            raise PermissionDenied(
                "Требуется одно из прав: "
                + ", ".join(f"«{PERMISSION_LABELS[item]}»" for item in permissions),
                details={"permissions": [item.value for item in permissions]},
            )

    async def require_any_permission(self, user: User) -> frozenset[Permission]:
        """Требует хотя бы одно право — вход в админ-панель как таковой."""
        granted = await self.permissions_for(user)
        if not granted:
            raise PermissionDenied("Доступ к администрированию не выдан")
        return granted
