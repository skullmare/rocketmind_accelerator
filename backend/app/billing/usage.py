"""Учёт потребления и списание с баланса.

Каждый вызов модели фиксируется двумя связанными записями: строкой
потребления (что вызвали, сколько токенов, по какой цене) и движением по
балансу (сколько за это списано). Отчёты биллинга строятся по первой,
деньги — по второй.

Проверка «можно ли начинать ход» тоже здесь: она смотрит на баланс и
превращает его в бюджет запуска в долларах, потому что цены моделей и
предохранители запуска выражены в долларах.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.balance import BalanceService
from app.billing.pricing import TokenPrices, rub_to_usd, usd_to_rub
from app.core.config import Settings
from app.core.errors import QuotaExceeded
from app.core.logging import get_logger
from app.db.models import (
    ALEX_AGENT_KEY,
    Agent,
    Company,
    Message,
    Run,
    RunStatus,
    UsageKind,
    UsageRecord,
)

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class UsagePage:
    """Страница журнала потребления вместе с названиями агентов.

    Названия приезжают отдельным словарём, а не колонкой в записи: агента
    могли переименовать или удалить уже после вызова, а запись потребления
    неизменяема и хранит только ключ.
    """

    records: list[UsageRecord]
    total: int
    agent_names: dict[str, str]


@dataclass(frozen=True, slots=True)
class UsageSummary:
    """Свод расходов компании за период."""

    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_rub: Decimal
    runs: int
    messages: int


class UsageService:
    """Фиксация потребления, списание и отчёты биллинга."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._balance = BalanceService(session)

    # --- Контроль перед запуском -------------------------------------------

    async def assert_can_start_run(self, company_id: UUID) -> float:
        """Проверяет баланс перед ходом и возвращает бюджет этого хода в USD.

        Бюджет хода — минимум из предохранителя настроек и того, что реально
        осталось на балансе: ход не может потратить больше, чем есть денег.
        """
        snapshot = await self._balance.snapshot(company_id)
        if not snapshot.is_positive:
            raise QuotaExceeded(
                "На балансе компании недостаточно средств — пополните баланс",
                details={"balance_rub": float(snapshot.amount_rub)},
            )

        active = await self._session.scalar(
            select(func.count(Run.id)).where(
                Run.company_id == company_id,
                Run.status.in_([RunStatus.queued, RunStatus.planning, RunStatus.running]),
            )
        )
        if int(active or 0) >= self._settings.run_max_parallel:
            raise QuotaExceeded(
                "Достигнут предел одновременных запусков",
                details={"limit": self._settings.run_max_parallel},
            )

        available_usd = rub_to_usd(snapshot.amount_rub, self._settings.usd_rub_rate)
        return min(self._settings.run_max_cost_usd, available_usd)

    # --- Фиксация потребления ----------------------------------------------

    async def record_llm_call(
        self,
        *,
        company_id: UUID,
        run_id: UUID | None,
        project_id: UUID | None,
        model_key: str,
        prices: TokenPrices,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        agent_key: str | None = None,
    ) -> UsageRecord:
        """Записывает вызов модели и списывает его стоимость с баланса."""
        return await self._record(
            company_id=company_id,
            run_id=run_id,
            project_id=project_id,
            kind=UsageKind.llm,
            resource_key=model_key,
            agent_key=agent_key,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            prices=prices,
            cost_usd=cost_usd,
            description=f"Вызов модели {model_key}",
        )

    async def record_tool_call(
        self,
        *,
        company_id: UUID,
        run_id: UUID | None,
        project_id: UUID | None,
        tool_key: str,
        cost_usd: float,
        agent_key: str | None = None,
    ) -> UsageRecord:
        """Записывает платный вызов инструмента."""
        return await self._record(
            company_id=company_id,
            run_id=run_id,
            project_id=project_id,
            kind=UsageKind.tool,
            resource_key=tool_key,
            agent_key=agent_key,
            input_tokens=0,
            output_tokens=0,
            prices=TokenPrices(0.0, 0.0),
            cost_usd=cost_usd,
            description=f"Вызов инструмента {tool_key}",
        )

    async def _record(
        self,
        *,
        company_id: UUID,
        run_id: UUID | None,
        project_id: UUID | None,
        kind: UsageKind,
        resource_key: str,
        agent_key: str | None,
        input_tokens: int,
        output_tokens: int,
        prices: TokenPrices,
        cost_usd: float,
        description: str,
    ) -> UsageRecord:
        rate = self._settings.usd_rub_rate
        cost_rub = usd_to_rub(cost_usd, rate)

        record = UsageRecord(
            company_id=company_id,
            run_id=run_id,
            project_id=project_id,
            kind=kind,
            resource_key=resource_key[:200],
            agent_key=agent_key[:64] if agent_key else None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_price_per_1m=prices.input_per_1m,
            output_price_per_1m=prices.output_per_1m,
            cost_usd=round(cost_usd, 8),
            usd_rub_rate=rate,
            cost_rub=cost_rub,
            created_at=datetime.now(UTC),
        )
        self._session.add(record)
        await self._session.flush()

        await self._balance.charge(
            company_id,
            cost_rub,
            description=description,
            run_id=run_id,
            usage_record_id=record.id,
        )
        return record

    # --- Отчёты -------------------------------------------------------------

    async def records(self, company_id: UUID, *, limit: int = 50, offset: int = 0) -> UsagePage:
        """Страница записей потребления с названиями агентов."""
        total = await self._session.scalar(
            select(func.count(UsageRecord.id)).where(UsageRecord.company_id == company_id)
        )
        rows = await self._session.execute(
            select(UsageRecord)
            .where(UsageRecord.company_id == company_id)
            .order_by(UsageRecord.created_at.desc())
            .limit(min(limit, 200))
            .offset(offset)
        )
        records = list(rows.scalars())
        names = await self._agent_names({record.agent_key for record in records})
        return UsagePage(records=records, total=int(total or 0), agent_names=names)

    async def _agent_names(self, keys: set[str | None]) -> dict[str, str]:
        """Названия агентов по их ключам — для интерфейса."""
        wanted = {key for key in keys if key}
        if not wanted:
            return {}

        rows = await self._session.execute(
            select(Agent.key, Agent.name).where(Agent.key.in_(wanted))
        )
        return dict(rows.all())  # type: ignore[arg-type]

    async def summary(self, company_id: UUID, *, days: int = 30) -> UsageSummary:
        """Итоги расходов компании за период."""
        since = datetime.now(UTC) - timedelta(days=days)
        row = (
            await self._session.execute(
                select(
                    func.count(UsageRecord.id),
                    func.coalesce(func.sum(UsageRecord.input_tokens), 0),
                    func.coalesce(func.sum(UsageRecord.output_tokens), 0),
                    func.coalesce(func.sum(UsageRecord.cost_usd), 0.0),
                    func.coalesce(func.sum(UsageRecord.cost_rub), 0),
                ).where(UsageRecord.company_id == company_id, UsageRecord.created_at >= since)
            )
        ).one()

        runs = await self._session.scalar(
            select(func.count(Run.id)).where(Run.company_id == company_id, Run.created_at >= since)
        )
        messages = await self._session.scalar(
            select(func.count(Message.id)).where(
                Message.company_id == company_id, Message.created_at >= since
            )
        )
        return UsageSummary(
            calls=int(row[0] or 0),
            input_tokens=int(row[1] or 0),
            output_tokens=int(row[2] or 0),
            cost_usd=round(float(row[3] or 0.0), 6),
            cost_rub=Decimal(str(row[4] or 0)),
            runs=int(runs or 0),
            messages=int(messages or 0),
        )

    async def breakdown(
        self, company_id: UUID, *, by: str = "agent_key", days: int = 30
    ) -> list[dict[str, object]]:
        """Разбивка расходов по агентам или по моделям.

        Одна функция на оба разреза: запрос отличается только колонкой
        группировки, а дублировать его ради разного имени поля незачем.
        В разрезе по агентам к каждой строке подставляется название агента:
        системный ключ пользователю ничего не говорит.

        Вызовы без агента — служебные, их делает сам Alex, поэтому пустой
        ключ сводится к нему прямо в группировке. Раньше подстановка шла
        после запроса, и разбивка приходила с двумя строками «Alex»:
        одна из записей с ключом, другая из записей без него.
        """
        by_agent = by != "model"
        column = (
            func.coalesce(UsageRecord.agent_key, ALEX_AGENT_KEY)
            if by_agent
            else UsageRecord.resource_key
        )
        since = datetime.now(UTC) - timedelta(days=days)

        rows = await self._session.execute(
            select(
                column.label("key"),
                func.sum(UsageRecord.cost_usd).label("cost_usd"),
                func.sum(UsageRecord.cost_rub).label("cost_rub"),
                func.sum(UsageRecord.input_tokens).label("input_tokens"),
                func.sum(UsageRecord.output_tokens).label("output_tokens"),
                func.count(UsageRecord.id).label("calls"),
            )
            .where(UsageRecord.company_id == company_id, UsageRecord.created_at >= since)
            .group_by(column)
            .order_by(func.sum(UsageRecord.cost_rub).desc())
        )
        # Строки читаются один раз: курсор результата одноразовый, и повторный
        # проход по `rows` возвращал пустоту — разбивка приезжала пустой, хотя
        # журнал вызовов был полон.
        grouped = list(rows)
        names = await self._agent_names({row.key for row in grouped}) if by_agent else {}
        return [
            {
                "key": row.key,
                "label": names.get(row.key, row.key),
                "cost_usd": round(float(row.cost_usd or 0), 6),
                "cost_rub": float(row.cost_rub or 0),
                "input_tokens": int(row.input_tokens or 0),
                "output_tokens": int(row.output_tokens or 0),
                "calls": int(row.calls or 0),
            }
            for row in grouped
        ]

    async def company_exists(self, company_id: UUID) -> bool:
        return await self._session.get(Company, company_id) is not None
