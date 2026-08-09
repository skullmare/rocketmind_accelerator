"""Тесты ролей и прав администрирования.

Проверяется то, что нельзя починить постфактум: потеря единственного полного
доступа к системе, роль с правом, которого нет в коде, и доступ к разделу,
который пользователю не выдавали.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError as SchemaValidationError

from app.core.errors import Conflict, PermissionDenied, ValidationError
from app.core.permissions import (
    ALL_PERMISSIONS,
    PERMISSION_DESCRIPTIONS,
    PERMISSION_LABELS,
    SYSTEM_ROLE_KEY,
    Permission,
    parse_permissions,
)
from app.db.models import Role, User
from app.schemas.admin import BalanceTopUpIn, RoleIn, RoleUpdateIn
from app.services.access import AccessService
from app.services.role_service import RoleService
from app.services.user_admin_service import MAX_TOPUP_RUB, UserAdminService


class _Result:
    """Результат запроса ровно с теми методами, которые вызывают сервисы."""

    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> list[Any]:
        return self._rows

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> Any:
        return self._rows[0] if self._rows else 0

    def all(self) -> list[Any]:
        return self._rows


class _SessionStub:
    """Сессия под сценарии ролей: найти сущность, выполнить запрос, записать.

    Полноценная БД здесь не нужна: правила, которые защищают эти тесты,
    живут в сервисах, а не в SQL.
    """

    def __init__(self, *, entity: Any = None, rows: list[Any] | None = None) -> None:
        self._entity = entity
        self._rows = rows or []
        self.added: list[Any] = []
        self.deleted: list[Any] = []

    async def get(self, _model: Any, _pk: Any) -> Any:
        return self._entity

    async def execute(self, _statement: Any) -> _Result:
        return _Result(self._rows)

    async def scalar(self, _statement: Any) -> Any:
        return self._rows[0] if self._rows else 0

    def add(self, entity: Any) -> None:
        self.added.append(entity)

    async def delete(self, entity: Any) -> None:
        self.deleted.append(entity)

    async def flush(self) -> None:
        return None


def _system_role() -> Role:
    return Role(
        id=uuid.uuid4(),
        key=SYSTEM_ROLE_KEY,
        name="Системный администратор",
        permissions=sorted(permission.value for permission in ALL_PERMISSIONS),
        is_system=True,
    )


# --- Каталог прав -----------------------------------------------------------


def test_every_permission_has_label_and_description() -> None:
    """Список прав уходит в интерфейс вместе с подписями — пробелов быть не может."""
    for permission in Permission:
        assert PERMISSION_LABELS[permission]
        assert PERMISSION_DESCRIPTIONS[permission]


def test_unknown_permission_is_ignored_when_reading() -> None:
    """Право, убранное из кода, не роняет чтение роли и доступа не даёт."""
    assert parse_permissions(["agents.manage", "orbital.lasers"]) == [Permission.agents_manage]


def test_permissions_are_deduplicated() -> None:
    assert parse_permissions(["roles.manage", "roles.manage"]) == [Permission.roles_manage]


# --- Системная роль ---------------------------------------------------------


async def test_system_role_cannot_be_edited() -> None:
    """Иначе администратор одним действием лишает систему полного доступа."""
    service = RoleService(_SessionStub(entity=_system_role()))  # type: ignore[arg-type]

    with pytest.raises(Conflict):
        await service.update(uuid.uuid4(), {"permissions": []})


async def test_system_role_cannot_be_deleted() -> None:
    service = RoleService(_SessionStub(entity=_system_role()))  # type: ignore[arg-type]

    with pytest.raises(Conflict):
        await service.delete(uuid.uuid4())


async def test_system_role_is_created_with_all_permissions() -> None:
    session = _SessionStub(rows=[])
    role = await RoleService(session).ensure_system_role()  # type: ignore[arg-type]

    assert role.is_system is True
    assert set(role.permissions) == {permission.value for permission in ALL_PERMISSIONS}


async def test_system_role_receives_new_permissions_on_upgrade() -> None:
    """Право появляется вместе с разделом админки — системная роль обязана его получить."""
    stale = _system_role()
    stale.permissions = [Permission.agents_manage.value]
    session = _SessionStub(entity=stale, rows=[stale])

    role = await RoleService(session).ensure_system_role()  # type: ignore[arg-type]

    assert set(role.permissions) == {permission.value for permission in ALL_PERMISSIONS}


# --- Обычные роли -----------------------------------------------------------


async def test_role_key_is_built_from_russian_name() -> None:
    """Администратор называет роль по-русски, а ключ обязан остаться латинским."""
    session = _SessionStub(rows=[])
    role = await RoleService(session).create(  # type: ignore[arg-type]
        {"name": "Контент-менеджер", "permissions": [Permission.knowledge_manage.value]}
    )

    assert role.key == "kontent_menedzher"
    assert role.is_system is False


async def test_unknown_permission_is_rejected_when_writing() -> None:
    """Выдать доступ, которого в системе нет, нельзя — роль соврала бы интерфейсу."""
    session = _SessionStub(rows=[])

    with pytest.raises(ValidationError):
        await RoleService(session).create(  # type: ignore[arg-type]
            {"name": "Всемогущий", "permissions": ["everything.manage"]}
        )


# --- Проверка доступа -------------------------------------------------------


async def test_permissions_are_union_of_roles() -> None:
    """Ролей у пользователя может быть несколько: права складываются."""
    session = _SessionStub(rows=[[Permission.agents_manage.value], [Permission.users_manage.value]])

    granted = await AccessService(session).permissions_for(User())  # type: ignore[arg-type]

    assert granted == frozenset({Permission.agents_manage, Permission.users_manage})


async def test_missing_permission_is_denied() -> None:
    session = _SessionStub(rows=[[Permission.agents_manage.value]])
    access = AccessService(session)  # type: ignore[arg-type]

    await access.require_permission(User(), Permission.agents_manage)
    with pytest.raises(PermissionDenied):
        await access.require_permission(User(), Permission.billing_manage)


async def test_user_without_roles_has_no_admin_access() -> None:
    """Флага «администратор» недостаточно: доступ дают только роли."""
    session = _SessionStub(rows=[])
    access = AccessService(session)  # type: ignore[arg-type]

    with pytest.raises(PermissionDenied):
        await access.require_any_permission(User(is_platform_admin=True))


# --- Пользователи и балансы -------------------------------------------------


def _user_admin(entity: Any = None, rows: list[Any] | None = None) -> UserAdminService:
    session = _SessionStub(entity=entity, rows=rows)
    return UserAdminService(session, RoleService(session), object())  # type: ignore[arg-type]


async def test_administrator_cannot_disable_himself() -> None:
    """Иначе восстановить себе вход через интерфейс уже не получится."""
    admin = User(id=uuid.uuid4(), email="admin@rocketmin.ai")
    service = _user_admin(entity=admin)

    with pytest.raises(ValidationError):
        await service.set_active(admin.id, is_active=False, actor_id=admin.id)


async def test_oversized_topup_is_rejected() -> None:
    """Опечатка в поле суммы не должна становиться миллионами на балансе."""
    service = _user_admin()

    with pytest.raises(ValidationError):
        await service.top_up_balance(uuid.uuid4(), MAX_TOPUP_RUB + Decimal("1"))


# --- Контракты форм ---------------------------------------------------------


def test_role_form_accepts_empty_permission_set() -> None:
    """Роль без прав допустима: её собирают постепенно."""
    assert RoleIn(name="Наблюдатель").permissions == []


def test_role_update_rejects_unknown_fields() -> None:
    """Ключ роли и системный признак через форму не меняются."""
    with pytest.raises(SchemaValidationError):
        RoleUpdateIn(is_system=True)  # type: ignore[call-arg]


def test_topup_requires_positive_amount() -> None:
    with pytest.raises(SchemaValidationError):
        BalanceTopUpIn(amount_rub=Decimal("0"))
