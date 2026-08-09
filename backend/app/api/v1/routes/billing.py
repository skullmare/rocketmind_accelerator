"""Маршруты биллинга: баланс, расходы, пополнение через ЮKassa.

Разделение ответственности здесь такое же, как и везде: маршрут разбирает
запрос, проверяет доступ к компании и зовёт сервис. Ни расчёта стоимости, ни
работы с платёжным API в этом файле нет.

Уведомление ЮKassa — единственный маршрут без аутентификации, поэтому оно
никому не верит на слово: из тела берётся только идентификатор платежа, а
статус и сумма перечитываются из API провайдера.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.api.deps import (
    AuditDep,
    BalanceDep,
    CompanyAccessDep,
    CurrentUser,
    PaymentDep,
    SettingsDep,
    TransferDep,
    UsageDep,
    UserBalanceDep,
    client_ip,
)
from app.core.logging import get_logger
from app.db.models import CompanyRole
from app.schemas.billing import (
    BalanceEntryOut,
    BalanceOut,
    PaymentOut,
    PersonalBalanceEntryOut,
    PersonalBalanceOut,
    TopUpIn,
    TransferIn,
    TransferOut,
    UsageBreakdownOut,
    UsagePageOut,
    UsageRecordOut,
    UsageSummaryOut,
)
from app.schemas.common import OkResponse
from app.services.audit_service import AuditAction

log = get_logger(__name__)

router = APIRouter(tags=["billing"])


@router.get("/companies/{company_id}/billing/balance", response_model=BalanceOut)
async def get_balance(
    company_id: UUID, access: CompanyAccessDep, balance: BalanceDep, settings: SettingsDep
) -> BalanceOut:
    """Текущий баланс компании."""
    snapshot = await balance.snapshot(company_id)
    return BalanceOut(
        amount_rub=round(float(snapshot.amount_rub), 2),
        total_topped_up_rub=round(float(snapshot.total_topped_up_rub), 2),
        total_spent_rub=round(float(snapshot.total_spent_rub), 2),
        usd_rub_rate=settings.usd_rub_rate,
    )


@router.get("/companies/{company_id}/billing/usage", response_model=UsagePageOut)
async def list_usage(
    company_id: UUID,
    access: CompanyAccessDep,
    usage: UsageDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> UsagePageOut:
    """Журнал вызовов: агент, токены, цена за 1M и стоимость в рублях."""
    page = await usage.records(company_id, limit=limit, offset=offset)
    items = []
    for record in page.records:
        item = UsageRecordOut.model_validate(record)
        item.agent_name = page.agent_names.get(record.agent_key or "")
        items.append(item)

    return UsagePageOut(
        items=items,
        total=page.total,
        has_more=offset + len(page.records) < page.total,
    )


@router.get("/companies/{company_id}/billing/summary", response_model=UsageSummaryOut)
async def usage_summary(
    company_id: UUID,
    access: CompanyAccessDep,
    usage: UsageDep,
    days: int = Query(default=30, ge=1, le=365),
) -> UsageSummaryOut:
    """Свод расходов компании за период."""
    summary = await usage.summary(company_id, days=days)
    return UsageSummaryOut(
        days=days,
        calls=summary.calls,
        input_tokens=summary.input_tokens,
        output_tokens=summary.output_tokens,
        cost_usd=summary.cost_usd,
        cost_rub=round(float(summary.cost_rub), 2),
        runs=summary.runs,
        messages=summary.messages,
    )


@router.get("/companies/{company_id}/billing/breakdown", response_model=list[UsageBreakdownOut])
async def usage_breakdown(
    company_id: UUID,
    access: CompanyAccessDep,
    usage: UsageDep,
    by: str = Query(default="agent", pattern="^(agent|model)$"),
    days: int = Query(default=30, ge=1, le=365),
) -> list[UsageBreakdownOut]:
    """Разбивка расходов по агентам или по моделям."""
    rows = await usage.breakdown(company_id, by=by, days=days)
    return [UsageBreakdownOut(**row) for row in rows]  # type: ignore[arg-type]


@router.get("/companies/{company_id}/billing/entries", response_model=list[BalanceEntryOut])
async def list_entries(
    company_id: UUID,
    access: CompanyAccessDep,
    balance: BalanceDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[BalanceEntryOut]:
    """Движения по балансу: пополнения и списания."""
    return [
        BalanceEntryOut.model_validate(entry)
        for entry in await balance.entries(company_id, limit=limit, offset=offset)
    ]


# --- Пополнение -------------------------------------------------------------


@router.post(
    "/companies/{company_id}/billing/topup",
    response_model=PaymentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_topup(
    company_id: UUID,
    payload: TopUpIn,
    request: Request,
    access: CompanyAccessDep,
    payments: PaymentDep,
    audit: AuditDep,
) -> PaymentOut:
    """Создаёт платёж и возвращает ссылку на страницу оплаты ЮKassa."""
    access.require(CompanyRole.admin)

    payment = await payments.create_topup(
        company_id=company_id,
        user=access.user,
        amount_rub=payload.amount_rub,
        return_url=payload.return_url,
    )
    await audit.record(
        AuditAction.balance_topup_started,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="payment",
        target_id=payment.id,
        ip_address=client_ip(request),
        payload={"amount_rub": float(payment.amount_rub)},
    )
    return PaymentOut.model_validate(payment)


# --- Личный баланс ----------------------------------------------------------


@router.get("/billing/personal", response_model=PersonalBalanceOut)
async def personal_balance(user: CurrentUser, personal: UserBalanceDep) -> PersonalBalanceOut:
    """Личный баланс пользователя и движения по нему.

    На него попадают остатки удалённых компаний; работу агентов он не
    оплачивает — деньги нужно перевести на баланс конкретной компании.
    """
    return PersonalBalanceOut(
        amount_rub=round(float(await personal.amount(user.id)), 2),
        entries=[
            PersonalBalanceEntryOut.model_validate(entry)
            for entry in await personal.entries(user.id)
        ],
    )


@router.post("/companies/{company_id}/billing/transfer", response_model=TransferOut)
async def transfer_from_personal(
    company_id: UUID,
    payload: TransferIn,
    request: Request,
    access: CompanyAccessDep,
    transfers: TransferDep,
    audit: AuditDep,
) -> TransferOut:
    """Переводит деньги с личного баланса пользователя на баланс компании."""
    access.require(CompanyRole.admin)

    result = await transfers.personal_to_company(access.user, access.company, payload.amount_rub)
    await audit.record(
        AuditAction.balance_transferred,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="company",
        target_id=company_id,
        ip_address=client_ip(request),
        payload={"amount_rub": float(result.amount_rub)},
    )
    return TransferOut(
        amount_rub=round(float(result.amount_rub), 2),
        personal_balance_rub=round(float(result.personal_balance_rub), 2),
        company_balance_rub=round(float(result.company_balance_rub), 2),
    )


@router.get("/companies/{company_id}/billing/payments", response_model=list[PaymentOut])
async def list_payments(
    company_id: UUID, access: CompanyAccessDep, payments: PaymentDep
) -> list[PaymentOut]:
    """История пополнений компании."""
    return [
        PaymentOut.model_validate(payment)
        for payment in await payments.list_for_company(company_id)
    ]


@router.post(
    "/companies/{company_id}/billing/payments/{payment_id}/refresh", response_model=PaymentOut
)
async def refresh_payment(
    company_id: UUID, payment_id: UUID, access: CompanyAccessDep, payments: PaymentDep
) -> PaymentOut:
    """Перечитывает состояние платежа у провайдера.

    Нужен для возврата пользователя со страницы оплаты: уведомление может
    ещё не дойти, а баланс должен обновиться сразу.
    """
    payment = await payments.get(company_id, payment_id)
    return PaymentOut.model_validate(await payments.refresh(payment))


@router.post("/billing/yookassa/webhook", response_model=OkResponse)
async def yookassa_webhook(payload: dict[str, Any], payments: PaymentDep) -> OkResponse:
    """Уведомление ЮKassa об изменении состояния платежа.

    Маршрут открыт (провайдер не может пройти нашу аутентификацию), поэтому
    телу уведомления мы не доверяем: из него берётся только идентификатор
    платежа, а сумма и статус читаются из API ЮKassa по нашим ключам.
    Подделанное уведомление ничего не зачислит.
    """
    from app.billing.yookassa import extract_payment_id
    from app.core.errors import NotFound

    external_id = extract_payment_id(payload)
    try:
        payment = await payments.sync_payment(external_id)
    except NotFound:
        # Платёж не наш (общий магазин с другим окружением). Отвечаем 200:
        # иначе провайдер будет повторять уведомление сутками.
        log.warning("yookassa_unknown_payment", external_id=external_id)
        return OkResponse(message="Платёж не относится к этой установке")

    log.info("yookassa_notification", payment_id=str(payment.id), status=payment.status)
    return OkResponse(message="Уведомление принято")
