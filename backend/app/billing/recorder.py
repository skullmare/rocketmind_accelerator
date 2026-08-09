"""Приёмник потребления для шлюза моделей.

Реализация `UsageSink` из `app.ai.llm.gateway`: превращает выполненный вызов
модели в запись потребления и списание с баланса компании.

Ключевое решение — **собственная сессия БД на каждое списание**. Ход Alex
живёт минутами и коммитит результат в самом конце; если бы списания
накапливались в его сессии, падение воркера стирало бы оплаченную провайдеру
работу. Короткая сессия фиксирует деньги сразу после ответа модели.
"""

from __future__ import annotations

from uuid import UUID

from app.ai.llm.cost import ModelPricing
from app.ai.providers.base import Usage
from app.billing.usage import UsageService
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.session import session_scope

log = get_logger(__name__)


class BillingUsageRecorder:
    """Списывает стоимость каждого вызова модели с баланса компании."""

    def __init__(
        self,
        settings: Settings,
        *,
        company_id: UUID,
        run_id: UUID | None = None,
        project_id: UUID | None = None,
    ) -> None:
        self._settings = settings
        self._company_id = company_id
        self._run_id = run_id
        self._project_id = project_id

    async def on_llm_call(
        self,
        *,
        model_key: str,
        pricing: ModelPricing,
        usage: Usage,
        cost_usd: float,
        agent_key: str | None,
    ) -> None:
        """Фиксирует вызов модели и снимает его стоимость с баланса."""
        async with session_scope() as session:
            await UsageService(session, self._settings).record_llm_call(
                company_id=self._company_id,
                run_id=self._run_id,
                project_id=self._project_id,
                model_key=model_key,
                prices=pricing,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_usd=cost_usd,
                agent_key=agent_key,
            )

    async def on_tool_call(self, *, tool_key: str, cost_usd: float, agent_key: str | None) -> None:
        """Фиксирует платный вызов инструмента (например, веб-поиска)."""
        async with session_scope() as session:
            await UsageService(session, self._settings).record_tool_call(
                company_id=self._company_id,
                run_id=self._run_id,
                project_id=self._project_id,
                tool_key=tool_key,
                cost_usd=cost_usd,
                agent_key=agent_key,
            )
