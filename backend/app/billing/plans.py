"""Тарифные планы и лимиты.

Планы описаны как данные в коде: их немного, они меняются редко, и их
изменение — осознанное продуктовое решение, которое должно проходить через
код-ревью. Индивидуальные условия (Enterprise) задаются через
`Subscription.limits_override` без правки этого файла.

Биллинг отделён от бизнес-логики: система знает только про «лимиты» и
«потребление». Подключение платёжного провайдера добавит адаптер и поля
внешних идентификаторов, не затрагивая остальной код.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.db.models.enums import PlanTier


@dataclass(frozen=True, slots=True)
class PlanLimits:
    """Лимиты тарифного плана на расчётный период (месяц)."""

    max_projects: int
    max_members: int
    max_runs_per_month: int
    max_cost_usd_per_month: float
    max_cost_usd_per_run: float
    max_documents: int
    max_storage_mb: int
    max_parallel_runs: int
    web_search_enabled: bool = True
    priority_support: bool = False
    #: Агенты, недоступные на этом тарифе (пусто = доступны все активные).
    excluded_agent_keys: frozenset[str] = field(default_factory=frozenset)

    def value_of(self, key: str) -> float | int | bool | None:
        return getattr(self, key, None)


@dataclass(frozen=True, slots=True)
class Plan:
    """Описание тарифа для UI и проверок."""

    tier: PlanTier
    name: str
    description: str
    price_usd_per_month: float
    limits: PlanLimits


PLANS: dict[PlanTier, Plan] = {
    PlanTier.free: Plan(
        tier=PlanTier.free,
        name="Free",
        description="Познакомиться с системой и проверить одну задачу.",
        price_usd_per_month=0.0,
        limits=PlanLimits(
            max_projects=1,
            max_members=1,
            max_runs_per_month=20,
            max_cost_usd_per_month=2.0,
            max_cost_usd_per_run=0.5,
            max_documents=10,
            max_storage_mb=100,
            max_parallel_runs=1,
        ),
    ),
    PlanTier.pro: Plan(
        tier=PlanTier.pro,
        name="Pro",
        description="Для основателя, который ведёт один-два проекта всерьёз.",
        price_usd_per_month=49.0,
        limits=PlanLimits(
            max_projects=10,
            max_members=3,
            max_runs_per_month=500,
            max_cost_usd_per_month=40.0,
            max_cost_usd_per_run=3.0,
            max_documents=200,
            max_storage_mb=5_000,
            max_parallel_runs=2,
        ),
    ),
    PlanTier.business: Plan(
        tier=PlanTier.business,
        name="Business",
        description="Для команды: общие проекты, роли, большие объёмы работы.",
        price_usd_per_month=199.0,
        limits=PlanLimits(
            max_projects=50,
            max_members=15,
            max_runs_per_month=3_000,
            max_cost_usd_per_month=250.0,
            max_cost_usd_per_run=10.0,
            max_documents=2_000,
            max_storage_mb=50_000,
            max_parallel_runs=5,
            priority_support=True,
        ),
    ),
    PlanTier.enterprise: Plan(
        tier=PlanTier.enterprise,
        name="Enterprise",
        description="Индивидуальные лимиты, приватные базы знаний, поддержка.",
        price_usd_per_month=0.0,
        limits=PlanLimits(
            max_projects=1_000,
            max_members=500,
            max_runs_per_month=100_000,
            max_cost_usd_per_month=10_000.0,
            max_cost_usd_per_run=100.0,
            max_documents=100_000,
            max_storage_mb=1_000_000,
            max_parallel_runs=20,
            priority_support=True,
        ),
    ),
}


def get_plan(tier: str | PlanTier) -> Plan:
    """Возвращает описание плана; неизвестный план трактуется как Free."""
    try:
        return PLANS[PlanTier(tier)]
    except (ValueError, KeyError):
        return PLANS[PlanTier.free]


def resolve_limits(tier: str | PlanTier, overrides: dict[str, object] | None) -> PlanLimits:
    """Накладывает индивидуальные условия поверх лимитов плана."""
    base = get_plan(tier).limits
    if not overrides:
        return base

    values = {
        field_name: overrides.get(field_name, getattr(base, field_name))
        for field_name in PlanLimits.__annotations__
        if field_name != "excluded_agent_keys"
    }
    return PlanLimits(**values, excluded_agent_keys=base.excluded_agent_keys)  # type: ignore[arg-type]
