"""Баланс компании: пополнение, списание, журнал движений.

Единственное место, где меняются деньги. Правила, которые сервис защищает:

  * любое изменение баланса сопровождается записью в журнал `balance_entries`;
  * строка баланса блокируется на время изменения (`SELECT ... FOR UPDATE`),
    поэтому параллельные списания не затирают друг друга;
  * баланс может уйти в минус только на стоимость уже выполненного вызова
    модели — деньги потрачены, и прятать это было бы неправдой; следующий
    запуск такая компания начать не сможет.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.pricing import quantize_rub
from app.core.errors import ValidationError
from app.core.logging import get_logger
from app.db.models import BalanceEntry, BalanceEntryKind, CompanyBalance

log = get_logger(__name__)

ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class BalanceSnapshot:
    """Состояние баланса компании."""

    amount_rub: Decimal
    total_topped_up_rub: Decimal
    total_spent_rub: Decimal

    @property
    def is_positive(self) -> bool:
        return self.amount_rub > ZERO


class BalanceService:
    """Операции с рублёвым балансом компании."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def snapshot(self, company_id: UUID) -> BalanceSnapshot:
        balance = await self._get_or_create(company_id)
        return BalanceSnapshot(
            amount_rub=balance.amount_rub,
            total_topped_up_rub=balance.total_topped_up_rub,
            total_spent_rub=balance.total_spent_rub,
        )

    async def credit(
        self,
        company_id: UUID,
        amount_rub: Decimal,
        *,
        kind: BalanceEntryKind = BalanceEntryKind.topup,
        description: str = "",
        payment_id: UUID | None = None,
    ) -> BalanceSnapshot:
        """Зачисляет деньги на баланс."""
        amount = quantize_rub(amount_rub)
        if amount <= ZERO:
            raise ValidationError("Сумма пополнения должна быть положительной")

        balance = await self._get_or_create(company_id, for_update=True)
        balance.amount_rub = quantize_rub(balance.amount_rub + amount)
        if kind is BalanceEntryKind.topup:
            balance.total_topped_up_rub = quantize_rub(balance.total_topped_up_rub + amount)

        self._session.add(
            BalanceEntry(
                company_id=company_id,
                kind=kind,
                amount_rub=amount,
                balance_after_rub=balance.amount_rub,
                description=description[:500],
                payment_id=payment_id,
                created_at=datetime.now(UTC),
            )
        )
        await self._session.flush()
        log.info(
            "balance_credited",
            company_id=str(company_id),
            amount_rub=str(amount),
            balance_rub=str(balance.amount_rub),
        )
        return BalanceSnapshot(
            amount_rub=balance.amount_rub,
            total_topped_up_rub=balance.total_topped_up_rub,
            total_spent_rub=balance.total_spent_rub,
        )

    async def charge(
        self,
        company_id: UUID,
        amount_rub: Decimal,
        *,
        description: str = "",
        run_id: UUID | None = None,
        usage_record_id: UUID | None = None,
    ) -> Decimal:
        """Списывает стоимость выполненной работы и возвращает остаток."""
        amount = quantize_rub(amount_rub)
        if amount <= ZERO:
            return (await self.snapshot(company_id)).amount_rub

        balance = await self._get_or_create(company_id, for_update=True)
        balance.amount_rub = quantize_rub(balance.amount_rub - amount)
        balance.total_spent_rub = quantize_rub(balance.total_spent_rub + amount)

        self._session.add(
            BalanceEntry(
                company_id=company_id,
                kind=BalanceEntryKind.charge,
                amount_rub=-amount,
                balance_after_rub=balance.amount_rub,
                description=description[:500],
                run_id=run_id,
                usage_record_id=usage_record_id,
                created_at=datetime.now(UTC),
            )
        )
        await self._session.flush()
        return balance.amount_rub

    async def drain(self, company_id: UUID, *, description: str) -> Decimal:
        """Списывает весь положительный остаток и возвращает снятую сумму.

        Используется при удалении компании: деньги не сгорают, а переходят
        владельцу. Отрицательный остаток (перерасход на последнем вызове)
        не переносится — предъявлять его владельцу лично не за что.
        """
        balance = await self._get_or_create(company_id, for_update=True)
        amount = quantize_rub(balance.amount_rub)
        if amount <= ZERO:
            return ZERO

        balance.amount_rub = ZERO
        self._session.add(
            BalanceEntry(
                company_id=company_id,
                kind=BalanceEntryKind.transfer_out,
                amount_rub=-amount,
                balance_after_rub=ZERO,
                description=description[:500],
                created_at=datetime.now(UTC),
            )
        )
        await self._session.flush()
        log.info("balance_drained", company_id=str(company_id), amount_rub=str(amount))
        return amount

    async def entries(
        self, company_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[BalanceEntry]:
        """Журнал движений — от новых к старым."""
        rows = await self._session.execute(
            select(BalanceEntry)
            .where(BalanceEntry.company_id == company_id)
            .order_by(BalanceEntry.created_at.desc())
            .limit(min(limit, 200))
            .offset(offset)
        )
        return list(rows.scalars())

    async def _get_or_create(self, company_id: UUID, *, for_update: bool = False) -> CompanyBalance:
        """Баланс компании; при первом обращении создаётся нулевым."""
        statement = select(CompanyBalance).where(CompanyBalance.company_id == company_id)
        if for_update:
            statement = statement.with_for_update()

        result = await self._session.execute(statement)
        balance = result.scalar_one_or_none()
        if balance is not None:
            return balance

        balance = CompanyBalance(company_id=company_id)
        self._session.add(balance)
        await self._session.flush()
        return balance
