"""Авторизация: проверка доступа к компании, проекту и ресурсам.

Единственное место, где принимаются решения о доступе. Правило простое:
любой ресурс принадлежит компании, и попасть к нему можно, только будучи её
участником с достаточной ролью.

Иерархия ролей: viewer < member < admin < owner.
Отдельно существует роль администратора платформы (`is_platform_admin`) —
она даёт доступ к настройке AI-инфраструктуры, но НЕ даёт доступа к данным
компаний: разделение намеренное.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.db.models import (
    Company,
    CompanyMember,
    CompanyRole,
    Project,
    Run,
    StoredFile,
    User,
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

    @staticmethod
    def require_platform_admin(user: User) -> None:
        """Доступ к админ-панели AI-инфраструктуры."""
        if not user.is_platform_admin:
            raise PermissionDenied("Требуются права администратора платформы")
