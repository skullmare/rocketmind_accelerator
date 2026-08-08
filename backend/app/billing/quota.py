"""Проверка квот и учёт потребления.

Два разных момента контроля:
  * **до старта** — можно ли вообще запускать ход (лимит запусков, бюджет
    месяца, число проектов). Отказ здесь дешёвый и понятный пользователю;
  * **во время** — бюджет конкретного хода, за который отвечает `RunBudget`.

Потребление пишется атомарными записями `usage_records`: это даёт честную
аналитику по агентам и моделям и не требует пересчёта при смене цен.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import PlanLimits, resolve_limits
from app.core.errors import QuotaExceeded
from app.core.logging import get_logger
from app.db.models import (
    Company,
    Message,
    Project,
    Run,
    RunStatus,
    StoredFile,
    Subscription,
    UsageKind,
    UsageRecord,
)

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class QuotaSnapshot:
    """Текущее состояние потребления компании."""

    plan: str
    limits: PlanLimits
    runs_this_month: int
    cost_this_month_usd: float
    projects: int
    storage_mb: float

    @property
    def runs_left(self) -> int:
        return max(self.limits.max_runs_per_month - self.runs_this_month, 0)

    @property
    def budget_left_usd(self) -> float:
        return max(self.limits.max_cost_usd_per_month - self.cost_this_month_usd, 0.0)


class QuotaService:
    """Проверка лимитов и учёт потребления компании."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_subscription(self, company_id: UUID) -> Subscription:
        """Возвращает подписку компании, создавая Free при первом обращении."""
        result = await self._session.execute(
            select(Subscription).where(Subscription.company_id == company_id)
        )
        subscription = result.scalar_one_or_none()
        if subscription is not None:
            return await self._roll_period_if_needed(subscription)

        now = datetime.now(UTC)
        subscription = Subscription(
            company_id=company_id,
            period_start=now,
            period_end=now + timedelta(days=30),
        )
        self._session.add(subscription)
        await self._session.flush()
        return subscription

    async def _roll_period_if_needed(self, subscription: Subscription) -> Subscription:
        """Переводит подписку в новый расчётный период, когда старый истёк."""
        now = datetime.now(UTC)
        if subscription.period_end > now:
            return subscription

        subscription.period_start = now
        subscription.period_end = now + timedelta(days=30)
        await self._session.flush()
        return subscription

    async def snapshot(self, company_id: UUID) -> QuotaSnapshot:
        """Собирает текущее потребление компании за расчётный период."""
        subscription = await self.get_subscription(company_id)
        limits = resolve_limits(subscription.plan, subscription.limits_override)

        runs = await self._session.scalar(
            select(func.count(Run.id)).where(
                Run.company_id == company_id,
                Run.created_at >= subscription.period_start,
            )
        )
        cost = await self._session.scalar(
            select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(
                UsageRecord.company_id == company_id,
                UsageRecord.created_at >= subscription.period_start,
            )
        )
        projects = await self._session.scalar(
            select(func.count(Project.id)).where(Project.company_id == company_id)
        )
        storage_bytes = await self._session.scalar(
            select(func.coalesce(func.sum(StoredFile.size_bytes), 0)).where(
                StoredFile.company_id == company_id
            )
        )

        return QuotaSnapshot(
            plan=subscription.plan,
            limits=limits,
            runs_this_month=int(runs or 0),
            cost_this_month_usd=float(cost or 0.0),
            projects=int(projects or 0),
            storage_mb=round(float(storage_bytes or 0) / (1024 * 1024), 2),
        )

    async def assert_can_start_run(self, company_id: UUID) -> float:
        """Проверяет лимиты перед ходом и возвращает бюджет этого хода в USD."""
        snapshot = await self.snapshot(company_id)

        if snapshot.runs_left <= 0:
            raise QuotaExceeded(
                "Исчерпан лимит запусков на текущий период",
                details={"limit": snapshot.limits.max_runs_per_month, "plan": snapshot.plan},
            )
        if snapshot.budget_left_usd <= 0:
            raise QuotaExceeded(
                "Исчерпан бюджет AI на текущий период",
                details={"limit": snapshot.limits.max_cost_usd_per_month, "plan": snapshot.plan},
            )

        active = await self._session.scalar(
            select(func.count(Run.id)).where(
                Run.company_id == company_id,
                Run.status.in_([RunStatus.queued, RunStatus.planning, RunStatus.running]),
            )
        )
        if int(active or 0) >= snapshot.limits.max_parallel_runs:
            raise QuotaExceeded(
                "Достигнут лимит одновременных запусков",
                details={"limit": snapshot.limits.max_parallel_runs},
            )

        # Бюджет хода не может превышать остаток месячного бюджета.
        return min(snapshot.limits.max_cost_usd_per_run, snapshot.budget_left_usd)

    async def assert_can_create_project(self, company_id: UUID) -> None:
        snapshot = await self.snapshot(company_id)
        if snapshot.projects >= snapshot.limits.max_projects:
            raise QuotaExceeded(
                "Достигнут лимит проектов для вашего тарифа",
                details={"limit": snapshot.limits.max_projects, "plan": snapshot.plan},
            )

    async def assert_can_upload(self, company_id: UUID, size_bytes: int) -> None:
        snapshot = await self.snapshot(company_id)
        projected_mb = snapshot.storage_mb + size_bytes / (1024 * 1024)
        if projected_mb > snapshot.limits.max_storage_mb:
            raise QuotaExceeded(
                "Недостаточно места в хранилище для вашего тарифа",
                details={"limit_mb": snapshot.limits.max_storage_mb},
            )

    async def record_usage(
        self,
        *,
        company_id: UUID,
        run_id: UUID | None,
        kind: UsageKind,
        resource_key: str,
        cost_usd: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        agent_key: str | None = None,
    ) -> None:
        """Фиксирует потребление."""
        self._session.add(
            UsageRecord(
                company_id=company_id,
                run_id=run_id,
                kind=kind,
                resource_key=resource_key[:200],
                agent_key=agent_key,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=round(cost_usd, 6),
                created_at=datetime.now(UTC),
            )
        )
        await self._session.flush()

    async def usage_breakdown(self, company_id: UUID, days: int = 30) -> list[dict[str, object]]:
        """Разбивка расходов по агентам за период — для дашборда компании."""
        since = datetime.now(UTC) - timedelta(days=days)
        rows = await self._session.execute(
            select(
                UsageRecord.agent_key,
                func.sum(UsageRecord.cost_usd).label("cost"),
                func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens).label("tokens"),
                func.count(UsageRecord.id).label("calls"),
            )
            .where(UsageRecord.company_id == company_id, UsageRecord.created_at >= since)
            .group_by(UsageRecord.agent_key)
            .order_by(func.sum(UsageRecord.cost_usd).desc())
        )
        return [
            {
                "agent_key": row.agent_key or "alex",
                "cost_usd": round(float(row.cost or 0), 4),
                "tokens": int(row.tokens or 0),
                "calls": int(row.calls or 0),
            }
            for row in rows
        ]

    async def messages_this_period(self, company_id: UUID) -> int:
        """Количество сообщений пользователей за период — метрика активности."""
        subscription = await self.get_subscription(company_id)
        total = await self._session.scalar(
            select(func.count(Message.id)).where(
                Message.company_id == company_id,
                Message.created_at >= subscription.period_start,
            )
        )
        return int(total or 0)

    async def company_exists(self, company_id: UUID) -> bool:
        return await self._session.get(Company, company_id) is not None
