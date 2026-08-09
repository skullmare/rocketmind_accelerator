"""Личный баланс пользователя: остатки удалённых компаний и переводы.

Зачем он нужен. Баланс закреплён за компанией, но компанию можно удалить —
и тогда её деньги должны куда-то деться. Сжигать их нельзя, возвращать
платежом провайдера сложно и небезопасно, поэтому остаток переходит на
личный баланс владельца, откуда он переводит его в любую свою компанию.

Правила те же, что и у баланса компании (`app/billing/balance.py`):
каждое изменение сопровождается записью в неизменяемый журнал, суммы
хранятся в `Numeric`, строка баланса блокируется на время изменения.
Личный баланс нельзя пополнить напрямую и с него ничего не списывается
за работу агентов — он только принимает остатки и отдаёт их компаниям.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.pricing import quantize_rub
from app.core.errors import ValidationError
from app.core.logging import get_logger
from app.db.models import BalanceEntryKind, UserBalance, UserBalanceEntry

log = get_logger(__name__)

ZERO = Decimal("0")


class UserBalanceService:
    """Операции с личным рублёвым балансом пользователя."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def amount(self, user_id: UUID) -> Decimal:
        balance = await self._get_or_create(user_id)
        return balance.amount_rub

    async def credit(
        self,
        user_id: UUID,
        amount_rub: Decimal,
        *,
        kind: BalanceEntryKind = BalanceEntryKind.transfer_in,
        description: str = "",
    ) -> Decimal:
        """Зачисляет деньги на личный баланс и возвращает остаток."""
        amount = quantize_rub(amount_rub)
        if amount <= ZERO:
            raise ValidationError("Сумма зачисления должна быть положительной")

        balance = await self._get_or_create(user_id, for_update=True)
        balance.amount_rub = quantize_rub(balance.amount_rub + amount)
        self._add_entry(balance, kind=kind, amount=amount, description=description)

        await self._session.flush()
        log.info("user_balance_credited", user_id=str(user_id), amount_rub=str(amount))
        return balance.amount_rub

    async def debit(
        self,
        user_id: UUID,
        amount_rub: Decimal,
        *,
        kind: BalanceEntryKind = BalanceEntryKind.transfer_out,
        description: str = "",
    ) -> Decimal:
        """Списывает деньги с личного баланса и возвращает остаток.

        В минус личный баланс не уходит: в отличие от баланса компании,
        здесь нет уже выполненной и оплаченной провайдеру работы.
        """
        amount = quantize_rub(amount_rub)
        if amount <= ZERO:
            raise ValidationError("Сумма перевода должна быть положительной")

        balance = await self._get_or_create(user_id, for_update=True)
        if balance.amount_rub < amount:
            raise ValidationError(
                "На личном балансе недостаточно средств",
                details={"balance_rub": float(balance.amount_rub)},
            )

        balance.amount_rub = quantize_rub(balance.amount_rub - amount)
        self._add_entry(balance, kind=kind, amount=-amount, description=description)

        await self._session.flush()
        log.info("user_balance_debited", user_id=str(user_id), amount_rub=str(amount))
        return balance.amount_rub

    async def entries(
        self, user_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[UserBalanceEntry]:
        """Журнал движений — от новых к старым."""
        rows = await self._session.execute(
            select(UserBalanceEntry)
            .where(UserBalanceEntry.user_id == user_id)
            .order_by(UserBalanceEntry.created_at.desc())
            .limit(min(limit, 200))
            .offset(offset)
        )
        return list(rows.scalars())

    def _add_entry(
        self, balance: UserBalance, *, kind: BalanceEntryKind, amount: Decimal, description: str
    ) -> None:
        self._session.add(
            UserBalanceEntry(
                user_id=balance.user_id,
                kind=kind,
                amount_rub=amount,
                balance_after_rub=balance.amount_rub,
                description=description[:500],
                created_at=datetime.now(UTC),
            )
        )

    async def _get_or_create(self, user_id: UUID, *, for_update: bool = False) -> UserBalance:
        """Личный баланс; при первом обращении создаётся нулевым."""
        statement = select(UserBalance).where(UserBalance.user_id == user_id)
        if for_update:
            statement = statement.with_for_update()

        result = await self._session.execute(statement)
        balance = result.scalar_one_or_none()
        if balance is not None:
            return balance

        balance = UserBalance(user_id=user_id)
        self._session.add(balance)
        await self._session.flush()
        return balance
