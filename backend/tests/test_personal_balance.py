"""Тесты личного баланса, удаления компании и аватарок агентов.

Проверяется то, что нельзя починить постфактум: деньги, которые исчезли при
удалении компании, и картинка, которая оказалась исполняемым документом.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.billing.balance import BalanceService
from app.billing.user_balance import UserBalanceService
from app.core.config import Settings
from app.core.errors import ValidationError
from app.db.models import (
    BalanceEntry,
    BalanceEntryKind,
    CompanyBalance,
    UserBalance,
    UserBalanceEntry,
)
from app.services.agent_avatar_service import ALLOWED_AVATAR_TYPES, AvatarVariant


class _BalanceSessionStub:
    """Сессия ровно под то, что делают сервисы баланса: найти, добавить, сбросить.

    Полноценная БД для этих проверок не нужна: правила, которые они защищают,
    живут в самих сервисах, а не в SQL.
    """

    def __init__(self, balance: object) -> None:
        self._balance = balance
        self.added: list[object] = []

    async def execute(self, statement: object) -> _BalanceSessionStub:
        return self

    def scalar_one_or_none(self) -> object:
        return self._balance

    def add(self, entity: object) -> None:
        self.added.append(entity)

    async def flush(self) -> None:
        return None


def _user_service(amount: str) -> tuple[UserBalanceService, _BalanceSessionStub, UserBalance]:
    balance = UserBalance(user_id=uuid.uuid4(), amount_rub=Decimal(amount))
    session = _BalanceSessionStub(balance)
    return UserBalanceService(session), session, balance  # type: ignore[arg-type]


def _company_service(amount: str) -> tuple[BalanceService, _BalanceSessionStub, CompanyBalance]:
    balance = CompanyBalance(
        company_id=uuid.uuid4(),
        amount_rub=Decimal(amount),
        total_topped_up_rub=Decimal("0"),
        total_spent_rub=Decimal("0"),
    )
    session = _BalanceSessionStub(balance)
    return BalanceService(session), session, balance  # type: ignore[arg-type]


# --- Приветственный баланс --------------------------------------------------


def test_new_company_starts_with_money_on_balance() -> None:
    """Нулевой баланс не давал пройти онбординг: первый же ход упирался в проверку."""
    assert Settings().welcome_balance_rub == Decimal("100")


# --- Личный баланс ----------------------------------------------------------


async def test_personal_balance_does_not_go_negative() -> None:
    """Личный баланс не уходит в минус.

    В отличие от баланса компании, за ним не стоит уже выполненная и
    оплаченная провайдеру работа — уходить в минус здесь не за что.
    """
    service, _, _ = _user_service("50")

    with pytest.raises(ValidationError):
        await service.debit(uuid.uuid4(), Decimal("50.01"))


async def test_personal_debit_is_written_to_journal_with_sign() -> None:
    service, session, balance = _user_service("300")

    remainder = await service.debit(balance.user_id, Decimal("120"))

    entry = next(item for item in session.added if isinstance(item, UserBalanceEntry))
    assert remainder == Decimal("180.0000")
    assert entry.amount_rub == Decimal("-120.0000")
    assert entry.balance_after_rub == remainder


async def test_personal_credit_is_written_to_journal() -> None:
    service, session, balance = _user_service("0")

    remainder = await service.credit(
        balance.user_id, Decimal("240.5"), description="Остаток удалённой компании"
    )

    entry = next(item for item in session.added if isinstance(item, UserBalanceEntry))
    assert remainder == Decimal("240.5000")
    assert entry.amount_rub == Decimal("240.5000")
    assert entry.kind is BalanceEntryKind.transfer_in


async def test_zero_transfer_is_rejected() -> None:
    """Перевод нуля создал бы движение, за которым не стоит денег."""
    service, _, balance = _user_service("100")

    with pytest.raises(ValidationError):
        await service.credit(balance.user_id, Decimal("0"))


# --- Остаток удалённой компании ---------------------------------------------


async def test_deleting_company_takes_whole_balance_out() -> None:
    """Остаток компании снимается целиком и попадает в журнал как списание."""
    service, session, balance = _company_service("742.5")

    amount = await service.drain(balance.company_id, description="Удаление компании")

    entry = next(item for item in session.added if isinstance(item, BalanceEntry))
    assert amount == Decimal("742.5000")
    assert balance.amount_rub == Decimal("0")
    assert entry.amount_rub == Decimal("-742.5000")
    assert entry.kind is BalanceEntryKind.transfer_out


async def test_overspent_company_transfers_nothing() -> None:
    """Долг компании владельцу лично не предъявляется, движения нет."""
    service, session, balance = _company_service("-3.2")

    amount = await service.drain(balance.company_id, description="Удаление компании")

    assert amount == Decimal("0")
    assert balance.amount_rub == Decimal("-3.2")
    assert not [item for item in session.added if isinstance(item, BalanceEntry)]


# --- Аватарки агентов -------------------------------------------------------


def test_avatar_variants_map_to_separate_columns() -> None:
    """Две картинки не должны затирать друг друга."""
    assert AvatarVariant.default.file_field != AvatarVariant.thinking.file_field
    assert AvatarVariant.default.url_field != AvatarVariant.thinking.url_field


def test_svg_is_not_an_allowed_avatar_format() -> None:
    """SVG — исполняемый документ и вектор XSS, аватаркой быть не может."""
    assert "image/svg+xml" not in ALLOWED_AVATAR_TYPES
    assert set(ALLOWED_AVATAR_TYPES) == {"image/png", "image/jpeg", "image/webp"}
