"""Переводы между личным балансом пользователя и балансом компании.

Отдельный модуль, потому что перевод — это две операции над разными
журналами, и обе обязаны произойти вместе. Оба сервиса работают в одной
сессии, поэтому транзакция запроса и есть гарантия атомарности: при ошибке
на второй половине откатывается и первая.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.balance import BalanceService
from app.billing.pricing import quantize_rub
from app.billing.user_balance import UserBalanceService
from app.core.logging import get_logger
from app.db.models import BalanceEntryKind, Company, User

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class TransferResult:
    """Итог перевода: сколько ушло и что осталось с обеих сторон."""

    amount_rub: Decimal
    personal_balance_rub: Decimal
    company_balance_rub: Decimal


class TransferService:
    """Движение денег между личным балансом и балансами компаний."""

    def __init__(self, session: AsyncSession) -> None:
        self._companies = BalanceService(session)
        self._users = UserBalanceService(session)

    async def company_to_owner(self, company: Company) -> Decimal:
        """Переносит остаток компании на личный баланс её владельца.

        Вызывается при удалении компании. Возвращает перенесённую сумму;
        ноль означает, что переносить было нечего.
        """
        amount = await self._companies.drain(
            company.id, description=f"Перевод остатка владельцу при удалении «{company.name}»"
        )
        if amount <= Decimal("0"):
            return amount

        await self._users.credit(
            company.owner_id,
            amount,
            kind=BalanceEntryKind.transfer_in,
            description=f"Остаток удалённой компании «{company.name}»",
        )
        log.info(
            "company_balance_transferred_to_owner",
            company_id=str(company.id),
            owner_id=str(company.owner_id),
            amount_rub=str(amount),
        )
        return amount

    async def personal_to_company(
        self, user: User, company: Company, amount_rub: Decimal
    ) -> TransferResult:
        """Пополняет баланс компании с личного баланса пользователя."""
        # Округляем один раз на входе: иначе списание и зачисление могли бы
        # разойтись на копейку и деньги «появились» бы из округления.
        amount = quantize_rub(amount_rub)
        personal = await self._users.debit(
            user.id,
            amount,
            kind=BalanceEntryKind.transfer_out,
            description=f"Пополнение баланса компании «{company.name}»",
        )
        company_balance = await self._companies.credit(
            company.id,
            amount,
            kind=BalanceEntryKind.transfer_in,
            description="Перевод с личного баланса",
        )
        return TransferResult(
            amount_rub=amount,
            personal_balance_rub=personal,
            company_balance_rub=company_balance.amount_rub,
        )
