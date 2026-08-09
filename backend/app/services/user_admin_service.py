"""Администрирование пользователей: список, роли, баланс.

Раздел отвечает на два вопроса администратора: кто пользуется системой и
сколько у него денег. Всё, что касается доступа, делегируется `RoleService`,
всё, что касается денег, — `UserBalanceService`: этот сервис их только
связывает и не двигает баланс сам.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.user_balance import UserBalanceService
from app.core.errors import NotFound, ValidationError
from app.core.logging import get_logger
from app.db.models import BalanceEntryKind, Role, User, UserBalance, UserBalanceEntry
from app.services.role_service import RoleService

log = get_logger(__name__)

#: Верхняя граница разового пополнения администратором. Ограничение не
#: техническое, а защитное: опечатка в поле суммы не должна превращаться
#: в миллионы рублей на балансе.
MAX_TOPUP_RUB = Decimal("1000000")


@dataclass(frozen=True, slots=True)
class UserRow:
    """Строка списка пользователей вместе с ролями и остатком баланса."""

    user: User
    roles: list[Role]
    balance_rub: Decimal


class UserAdminService:
    """Список пользователей, выдача ролей и пополнение личного баланса."""

    def __init__(
        self, session: AsyncSession, roles: RoleService, balances: UserBalanceService
    ) -> None:
        self._session = session
        self._roles = roles
        self._balances = balances

    async def list_users(
        self, *, query: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[UserRow], int]:
        """Страница пользователей и общее количество.

        Баланс подтягивается внешним соединением: строка личного баланса
        создаётся при первом движении, и у большинства пользователей её
        просто нет — это ноль, а не отсутствие пользователя.
        """
        conditions = []
        needle = (query or "").strip().lower()
        if needle:
            pattern = f"%{needle}%"
            conditions.append(
                or_(func.lower(User.email).like(pattern), func.lower(User.full_name).like(pattern))
            )

        total = await self._session.scalar(select(func.count(User.id)).where(*conditions))
        rows = await self._session.execute(
            select(User, UserBalance.amount_rub)
            .outerjoin(UserBalance, UserBalance.user_id == User.id)
            .where(*conditions)
            .order_by(User.created_at.desc())
            .limit(min(limit, 200))
            .offset(offset)
        )
        found = rows.all()

        users = [user for user, _ in found]
        roles_by_user = await self._roles.roles_by_user([user.id for user in users])
        return [
            UserRow(
                user=user,
                roles=roles_by_user.get(user.id, []),
                balance_rub=amount if amount is not None else Decimal("0"),
            )
            for user, amount in found
        ], int(total or 0)

    async def get(self, user_id: UUID) -> User:
        user = await self._session.get(User, user_id)
        if user is None:
            raise NotFound("Пользователь не найден")
        return user

    async def row(self, user_id: UUID) -> UserRow:
        """Пользователь вместе с ролями и остатком баланса."""
        user = await self.get(user_id)
        return UserRow(
            user=user,
            roles=await self._roles.roles_for_user(user.id),
            balance_rub=await self._balances.amount(user.id),
        )

    async def set_roles(
        self, user_id: UUID, role_ids: list[UUID], *, granted_by: UUID
    ) -> list[Role]:
        """Заменяет набор ролей пользователя."""
        user = await self.get(user_id)
        return await self._roles.set_user_roles(user, role_ids, granted_by=granted_by)

    async def set_active(self, user_id: UUID, *, is_active: bool, actor_id: UUID) -> User:
        """Включает или отключает учётную запись.

        Отключить самого себя нельзя: администратор, случайно закрывший себе
        вход, восстановить его через интерфейс уже не сможет.
        """
        user = await self.get(user_id)
        if user.id == actor_id and not is_active:
            raise ValidationError("Нельзя отключить собственную учётную запись")

        user.is_active = is_active
        await self._session.flush()
        log.info("user_active_changed", user_id=str(user.id), is_active=is_active)
        return user

    async def top_up_balance(
        self, user_id: UUID, amount_rub: Decimal, *, description: str = ""
    ) -> Decimal:
        """Пополняет личный баланс пользователя и возвращает остаток.

        Движение попадает в тот же неизменяемый журнал, что и переводы:
        ручное пополнение обязано быть видно наравне с остальными.
        """
        if amount_rub > MAX_TOPUP_RUB:
            raise ValidationError(
                "Слишком большая сумма пополнения",
                details={"max_rub": float(MAX_TOPUP_RUB)},
            )

        user = await self.get(user_id)
        return await self._balances.credit(
            user.id,
            amount_rub,
            kind=BalanceEntryKind.topup,
            description=description or "Пополнение администратором",
        )

    async def balance_entries(self, user_id: UUID, *, limit: int = 50) -> list[UserBalanceEntry]:
        """Журнал движений по личному балансу пользователя."""
        await self.get(user_id)
        return await self._balances.entries(user_id, limit=limit)
