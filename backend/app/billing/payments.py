"""Пополнение баланса компании.

Сценарий целиком:

    пользователь → создать платёж → ссылка ЮKassa → оплата → уведомление
                                                              ↓
                        перечитать платёж из API → зачислить на баланс

Зачисление идемпотентно: платёж, у которого уже проставлен `credited_at`,
второй раз баланс не пополняет. Это важно, потому что ЮKassa повторяет
уведомление, пока не получит ответ 200, а пользователь ещё и возвращается на
страницу оплаты, вызывая проверку статуса вручную.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.balance import BalanceService
from app.billing.yookassa import YooKassaClient, YooKassaPayment
from app.core.config import Settings
from app.core.errors import NotFound, ValidationError
from app.core.logging import get_logger
from app.db.models import Payment, PaymentStatus, User

log = get_logger(__name__)

MIN_TOPUP_RUB = Decimal("100")
MAX_TOPUP_RUB = Decimal("1000000")


class PaymentService:
    """Создание платежей и зачисление оплаченных сумм на баланс."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._balance = BalanceService(session)

    async def create_topup(
        self, *, company_id: UUID, user: User, amount_rub: Decimal, return_url: str | None = None
    ) -> Payment:
        """Создаёт платёж и возвращает запись со ссылкой на оплату."""
        amount = amount_rub.quantize(Decimal("0.01"))
        if amount < MIN_TOPUP_RUB or amount > MAX_TOPUP_RUB:
            raise ValidationError(
                f"Сумма пополнения должна быть от {MIN_TOPUP_RUB:.0f} до {MAX_TOPUP_RUB:.0f} ₽"
            )

        payment = Payment(
            company_id=company_id,
            created_by=user.id,
            amount_rub=amount,
            status=PaymentStatus.pending,
            description=f"Пополнение баланса R-Accelerator на {amount:.2f} ₽",
        )
        self._session.add(payment)
        await self._session.flush()

        client = self._client()
        try:
            remote = await client.create_payment(
                amount_rub=amount,
                description=payment.description,
                return_url=return_url or self._settings.yookassa_return_url,
                company_id=company_id,
                # Идентификатор нашей записи — естественный ключ идемпотентности:
                # повтор запроса не создаст второй платёж у провайдера.
                idempotence_key=str(payment.id),
            )
        finally:
            await client.aclose()

        payment.external_id = remote.id
        payment.status = remote.status
        payment.confirmation_url = remote.confirmation_url
        await self._session.flush()

        log.info(
            "payment_created",
            company_id=str(company_id),
            payment_id=str(payment.id),
            amount_rub=str(amount),
        )
        return payment

    async def sync_payment(self, external_id: str) -> Payment:
        """Перечитывает платёж у провайдера и зачисляет его при успехе."""
        payment = await self._get_by_external_id(external_id)

        client = self._client()
        try:
            remote = await client.get_payment(external_id)
        finally:
            await client.aclose()

        return await self._apply(payment, remote)

    async def refresh(self, payment: Payment) -> Payment:
        """Обновляет состояние платежа по запросу пользователя."""
        if payment.external_id is None or payment.credited_at is not None:
            return payment
        return await self.sync_payment(payment.external_id)

    async def _apply(self, payment: Payment, remote: YooKassaPayment) -> Payment:
        """Приводит запись в соответствие с состоянием у провайдера."""
        payment.status = remote.status

        if not remote.is_succeeded or payment.credited_at is not None:
            await self._session.flush()
            return payment

        # Сумма берётся из ответа API, а не из нашей записи: зачисляем ровно
        # столько, сколько провайдер подтвердил как оплаченное.
        await self._balance.credit(
            payment.company_id,
            remote.amount_rub,
            description=payment.description or "Пополнение баланса",
            payment_id=payment.id,
        )
        payment.amount_rub = remote.amount_rub
        payment.credited_at = datetime.now(UTC)
        await self._session.flush()

        log.info(
            "payment_credited",
            company_id=str(payment.company_id),
            payment_id=str(payment.id),
            amount_rub=str(remote.amount_rub),
        )
        return payment

    async def list_for_company(self, company_id: UUID, *, limit: int = 50) -> list[Payment]:
        rows = await self._session.execute(
            select(Payment)
            .where(Payment.company_id == company_id)
            .order_by(Payment.created_at.desc())
            .limit(min(limit, 200))
        )
        return list(rows.scalars())

    async def get(self, company_id: UUID, payment_id: UUID) -> Payment:
        payment = await self._session.get(Payment, payment_id)
        if payment is None or payment.company_id != company_id:
            raise NotFound("Платёж не найден")
        return payment

    async def _get_by_external_id(self, external_id: str) -> Payment:
        result = await self._session.execute(
            select(Payment).where(Payment.external_id == external_id)
        )
        payment = result.scalar_one_or_none()
        if payment is None:
            raise NotFound("Платёж не найден")
        return payment

    def _client(self) -> YooKassaClient:
        return YooKassaClient(
            shop_id=self._settings.yookassa_shop_id,
            secret_key=self._settings.yookassa_secret_key,
        )
