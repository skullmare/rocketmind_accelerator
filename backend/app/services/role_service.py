"""Роли администрирования: набор прав и его выдача пользователям.

Роль — данные: администратор собирает её из списка прав (`app/core/permissions.py`)
и выдаёт пользователям. Инварианты, которые сервис обязан защищать:

  * системная роль создаётся при инициализации, содержит все права и не
    может быть изменена или удалена — иначе систему можно оставить без
    единственного полного доступа;
  * право, которого нет в коде, ролью не выдаётся: список прав закрытый;
  * `User.is_platform_admin` — производная отметка «держит системную роль»,
    и она пересчитывается здесь же, в одном месте.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, ValidationError
from app.core.logging import get_logger
from app.core.permissions import (
    ALL_PERMISSIONS,
    SYSTEM_ROLE_DESCRIPTION,
    SYSTEM_ROLE_KEY,
    SYSTEM_ROLE_NAME,
    Permission,
    parse_permissions,
)
from app.core.text import slugify
from app.db.models import Role, User, UserRole

log = get_logger(__name__)


class RoleService:
    """CRUD ролей и выдача их пользователям."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # --- Чтение -------------------------------------------------------------

    async def list_all(self) -> list[Role]:
        """Роли: системная первой, дальше по названию."""
        rows = await self._session.execute(select(Role).order_by(Role.is_system.desc(), Role.name))
        return list(rows.scalars())

    async def get(self, role_id: UUID) -> Role:
        role = await self._session.get(Role, role_id)
        if role is None:
            raise NotFound("Роль не найдена")
        return role

    async def user_counts(self) -> dict[UUID, int]:
        """Сколько пользователей у каждой роли — для списка ролей в интерфейсе."""
        rows = await self._session.execute(
            select(UserRole.role_id, func.count(UserRole.id)).group_by(UserRole.role_id)
        )
        return {role_id: int(total) for role_id, total in rows.all()}

    async def roles_for_user(self, user_id: UUID) -> list[Role]:
        rows = await self._session.execute(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id)
            .order_by(Role.is_system.desc(), Role.name)
        )
        return list(rows.scalars())

    async def roles_by_user(self, user_ids: list[UUID]) -> dict[UUID, list[Role]]:
        """Роли сразу для списка пользователей — чтобы не делать запрос на строку."""
        if not user_ids:
            return {}

        rows = await self._session.execute(
            select(UserRole.user_id, Role)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id.in_(user_ids))
            .order_by(Role.is_system.desc(), Role.name)
        )
        grouped: dict[UUID, list[Role]] = {user_id: [] for user_id in user_ids}
        for user_id, role in rows.all():
            grouped.setdefault(user_id, []).append(role)
        return grouped

    # --- Изменение ----------------------------------------------------------

    async def create(self, payload: dict[str, Any]) -> Role:
        """Создаёт роль. Ключ строится из названия, если не задан явно."""
        permissions = self._validated_permissions(payload.get("permissions") or [])
        key = await self._unique_key(str(payload.get("key") or "") or str(payload["name"]))

        role = Role(
            key=key,
            name=str(payload["name"]).strip(),
            description=payload.get("description"),
            permissions=[permission.value for permission in permissions],
            is_system=False,
        )
        self._session.add(role)
        await self._session.flush()
        log.info("role_created", role_key=role.key, permissions=len(permissions))
        return role

    async def update(self, role_id: UUID, payload: dict[str, Any]) -> Role:
        """Обновляет роль. Системная роль неизменяема, ключ не меняется."""
        role = await self.get(role_id)
        self._assert_editable(role)

        if "permissions" in payload:
            permissions = self._validated_permissions(payload["permissions"] or [])
            role.permissions = [permission.value for permission in permissions]
        if "name" in payload and payload["name"] is not None:
            role.name = str(payload["name"]).strip()
        if "description" in payload:
            role.description = payload["description"]

        await self._session.flush()
        log.info("role_updated", role_key=role.key)
        return role

    async def delete(self, role_id: UUID) -> None:
        """Удаляет роль вместе с её выдачами. Системная роль защищена.

        Признак полного доступа у пользователей при этом не меняется: его
        даёт только системная роль, а её удалить нельзя.
        """
        role = await self.get(role_id)
        self._assert_editable(role)

        await self._session.delete(role)
        await self._session.flush()
        log.info("role_deleted", role_key=role.key)

    async def set_user_roles(
        self, user: User, role_ids: list[UUID], *, granted_by: UUID | None = None
    ) -> list[Role]:
        """Заменяет набор ролей пользователя переданным списком."""
        unique_ids = list(dict.fromkeys(role_ids))
        if unique_ids:
            found = await self._session.execute(
                select(func.count(Role.id)).where(Role.id.in_(unique_ids))
            )
            if int(found.scalar_one() or 0) != len(unique_ids):
                raise NotFound("Часть ролей не найдена")

        await self._session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        for role_id in unique_ids:
            self._session.add(UserRole(user_id=user.id, role_id=role_id, granted_by=granted_by))
        await self._session.flush()

        roles = await self.roles_for_user(user.id)
        user.is_platform_admin = any(role.is_system for role in roles)
        await self._session.flush()
        log.info("user_roles_changed", user_id=str(user.id), roles=len(roles))
        return roles

    # --- Инициализация системы ---------------------------------------------

    async def ensure_system_role(self) -> Role:
        """Создаёт системную роль или дополняет её новыми правами.

        Права добавляются в код вместе с разделами админки. Системная роль
        обязана содержать их все — иначе после обновления системный
        администратор потерял бы доступ к новому разделу.
        """
        result = await self._session.execute(select(Role).where(Role.key == SYSTEM_ROLE_KEY))
        role = result.scalar_one_or_none()
        full_set = sorted(permission.value for permission in ALL_PERMISSIONS)

        if role is None:
            role = Role(
                key=SYSTEM_ROLE_KEY,
                name=SYSTEM_ROLE_NAME,
                description=SYSTEM_ROLE_DESCRIPTION,
                permissions=full_set,
                is_system=True,
            )
            self._session.add(role)
            await self._session.flush()
            log.info("system_role_created", role_key=role.key)
            return role

        if sorted(role.permissions) != full_set:
            role.permissions = full_set
            await self._session.flush()
            log.info("system_role_permissions_synced", role_key=role.key)
        return role

    async def grant_system_role(self, user: User, *, granted_by: UUID | None = None) -> Role:
        """Выдаёт пользователю системную роль (первичная инициализация)."""
        role = await self.ensure_system_role()
        existing = await self._session.execute(
            select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == role.id)
        )
        if existing.scalar_one_or_none() is None:
            self._session.add(UserRole(user_id=user.id, role_id=role.id, granted_by=granted_by))
        user.is_platform_admin = True
        await self._session.flush()
        log.info("system_role_granted", user_id=str(user.id))
        return role

    async def has_system_administrator(self) -> bool:
        """Есть ли в системе хотя бы один держатель системной роли."""
        total = await self._session.scalar(
            select(func.count(UserRole.id))
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.is_system.is_(True))
        )
        return bool(total)

    # --- Внутреннее ---------------------------------------------------------

    @staticmethod
    def _assert_editable(role: Role) -> None:
        if role.is_system:
            raise Conflict(f"Роль «{role.name}» системная: её нельзя изменить или удалить")

    @staticmethod
    def _validated_permissions(values: list[Any]) -> list[Permission]:
        """Проверяет, что все переданные права существуют.

        В отличие от чтения роли из базы, здесь неизвестное право — ошибка:
        администратор пытается выдать доступ, которого в системе нет, и
        молчаливое отбрасывание превратилось бы в роль, работающую не так,
        как она выглядит в интерфейсе.
        """
        permissions = parse_permissions(values)
        unknown = sorted({str(value) for value in values} - {p.value for p in permissions})
        if unknown:
            raise ValidationError(
                "Неизвестные права доступа",
                details={"unknown": unknown, "available": sorted(p.value for p in Permission)},
            )
        return permissions

    async def _unique_key(self, source: str) -> str:
        """Свободный идентификатор роли, построенный из названия."""
        base = slugify(source).replace("-", "_") or "role"
        base = base[:56]

        taken = await self._session.execute(select(Role.key))
        existing = set(taken.scalars())
        if base not in existing:
            return base

        for suffix in range(2, 100):
            candidate = f"{base}_{suffix}"
            if candidate not in existing:
                return candidate
        return f"{base}_{uuid4().hex[:6]}"
