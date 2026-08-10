"""Исполнитель плана: запуск шагов по волнам с контролем параллелизма.

Зачем нужен отдельно от диалогового делегирования: когда задача требует
восьми агентов со связями между ними («сделай полный бизнес-план»), гонять
каждый шаг через отдельный ход Alex дорого — каждый круг это ещё один вызов
модели с растущим контекстом. `run_workflow` позволяет Alex один раз описать
граф работ, а исполнитель прогоняет его волнами, параллеля независимые ветки.

Ответственность модуля узкая — выполнить уже валидированный план:
  * шаги одной волны идут параллельно, но не более `max_parallel` одновременно;
  * падение одного шага не убивает всю волну — план продолжается, если у
    оставшихся шагов нет зависимости от упавшего;
  * каждый шаг публикует события начала, прогресса и завершения;
  * состояние шага фиксируется в БД, чтобы UI и аудит видели одну картину.
"""

from __future__ import annotations

import asyncio
import time
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.ai.agents.context import BusinessContext, RunMemory, StepOutcome
from app.ai.agents.repository import LoadedAgent
from app.ai.agents.runtime import AgentRuntime, AgentTask, StopCheck
from app.ai.events.publisher import RunEventPublisher
from app.ai.events.types import EventType
from app.ai.llm.gateway import LLMGateway
from app.ai.orchestration.budget import BudgetExceeded, RunBudget
from app.ai.orchestration.cancellation import TurnCancelled
from app.ai.orchestration.plan import PlanStep, ValidatedPlan
from app.ai.tools.base import ToolContext
from app.core.logging import get_logger
from app.db.models import RunStep, StepStatus
from app.db.session import SessionGuard

log = get_logger(__name__)


@dataclass(slots=True)
class ExecutionOutcome:
    """Итог исполнения плана."""

    completed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def has_any_result(self) -> bool:
        return bool(self.completed)


class PlanExecutor:
    """Выполняет валидированный план."""

    def __init__(
        self,
        *,
        guard: SessionGuard,
        gateway: LLMGateway,
        publisher: RunEventPublisher,
        budget: RunBudget,
        control: StopCheck,
        run_id: UUID,
        company_id: UUID,
        project_id: UUID,
        agents: dict[str, LoadedAgent],
        business: BusinessContext,
        memory: RunMemory,
    ) -> None:
        self._guard = guard
        self._gateway = gateway
        self._publisher = publisher
        self._budget = budget
        self._control = control
        self._run_id = run_id
        self._company_id = company_id
        self._project_id = project_id
        self._agents = agents
        self._business = business
        self._memory = memory
        self._semaphore = asyncio.Semaphore(budget.max_parallel)

    async def execute(self, plan: ValidatedPlan, *, wave_offset: int = 0) -> ExecutionOutcome:
        """Выполняет план по волнам и возвращает сводку."""
        outcome = ExecutionOutcome()

        for wave_index, wave in enumerate(plan.waves, start=wave_offset):
            self._control.raise_if_stopped()
            self._budget.check_all()
            await self._warn_if_near_limit()

            runnable = [step for step in wave if self._dependencies_satisfied(step)]
            for step in wave:
                if step not in runnable:
                    outcome.skipped.append(step.step_key)
                    await self._mark_skipped(step)

            if not runnable:
                continue

            results = await asyncio.gather(
                *(self._run_step(step, wave_index) for step in runnable),
                return_exceptions=True,
            )

            for step, result in zip(runnable, results, strict=True):
                if isinstance(result, BudgetExceeded | TurnCancelled):
                    # Бюджет исчерпан или ход остановлен — прекращаем весь план.
                    log.warning("execution_interrupted", reason=type(result).__name__)
                    raise result
                if isinstance(result, BaseException):
                    outcome.failed.append(step.step_key)
                else:
                    outcome.completed.append(step.step_key)

        return outcome

    def _dependencies_satisfied(self, step: PlanStep) -> bool:
        """Шаг выполним, только если все его зависимости дали результат."""
        return all(self._memory.get(key) is not None for key in step.depends_on)

    async def _run_step(self, step: PlanStep, wave_index: int) -> StepOutcome:
        """Выполняет один шаг плана под семафором параллелизма."""
        async with self._semaphore:
            self._control.raise_if_stopped()
            self._budget.check_all()
            self._budget.register_step()

            loaded = self._agents.get(step.agent_key)
            if loaded is None:
                raise ValueError(f"Агент {step.agent_key} недоступен")

            definition = loaded.definition
            started = time.monotonic()
            record = await self._create_step_record(step, loaded, wave_index)

            await self._publisher.emit(
                EventType.agent_started,
                {
                    "step_key": step.step_key,
                    "agent_key": definition.key,
                    "agent_name": definition.name,
                    "objective": step.objective,
                    "wave": wave_index,
                    "avatar_url": definition.avatar_url,
                },
                step_key=step.step_key,
                agent_key=definition.key,
            )
            await self._publisher.thinking(
                definition.key, definition.name, f"Приступаю к задаче: {step.objective[:200]}"
            )

            runtime = AgentRuntime(
                gateway=self._gateway,
                publisher=self._publisher,
                tools=loaded.tools,
                tool_context=ToolContext(
                    run_id=self._run_id,
                    company_id=self._company_id,
                    project_id=self._project_id,
                    agent_key=definition.key,
                    step_key=step.step_key,
                    knowledge_base_ids=loaded.knowledge_base_ids,
                ),
                tool_call_limits=loaded.tool_call_limits,
                control=self._control,
            )

            cost_before = self._gateway.usage.cost_rub
            try:
                outcome = await runtime.run(
                    definition,
                    AgentTask(
                        step_key=step.step_key,
                        objective=step.objective,
                        depends_on=step.depends_on,
                        parameters=step.parameters,
                    ),
                    self._business,
                    self._memory,
                )
            except (BudgetExceeded, TurnCancelled, asyncio.CancelledError):
                # Снятие задачи закрывает шаг так же, как остановка: запись,
                # оставшаяся «выполняется», врёт и в пайплайне, и в аудите.
                with suppress(Exception):
                    await self._fail_step(record, "Работа остановлена")
                raise
            except Exception as exc:  # падение шага изолируем, план продолжается
                log.warning(
                    "step_failed",
                    step=step.step_key,
                    agent=step.agent_key,
                    error=str(exc),
                )
                await self._fail_step(record, str(exc)[:500])
                await self._publisher.error(
                    f"Агент «{definition.name}» не смог выполнить шаг",
                    code="step_failed",
                    step_key=step.step_key,
                    agent_key=definition.key,
                    recoverable=True,
                )
                raise

            duration = round(time.monotonic() - started, 2)
            spent = self._gateway.usage.cost_rub - cost_before
            self._budget.register_cost(spent)
            self._memory.add(outcome)

            record.status = StepStatus.completed
            record.output = {
                "content": outcome.content,
                "highlights": outcome.highlights,
                "data": outcome.data,
            }
            record.summary = outcome.summary
            record.cost_rub = round(spent, 6)
            record.finished_at = datetime.now(UTC)
            await self._guard.flush()

            await self._publisher.emit(
                EventType.agent_result,
                {
                    "step_key": step.step_key,
                    "agent_key": definition.key,
                    "summary": outcome.summary,
                    "highlights": outcome.highlights,
                },
                step_key=step.step_key,
                agent_key=definition.key,
            )
            await self._publisher.emit(
                EventType.agent_finished,
                {
                    "step_key": step.step_key,
                    "agent_key": definition.key,
                    "status": "completed",
                    "duration_seconds": duration,
                },
                step_key=step.step_key,
                agent_key=definition.key,
            )
            return outcome

    async def _create_step_record(
        self, step: PlanStep, loaded: LoadedAgent, wave_index: int
    ) -> RunStep:
        """Создаёт запись шага в БД в статусе «выполняется»."""
        record = RunStep(
            run_id=self._run_id,
            agent_id=loaded.record.id,
            agent_key=loaded.record.key,
            step_key=step.step_key,
            position=wave_index,
            wave=wave_index,
            depends_on=step.depends_on,
            objective=step.objective[:4000],
            status=StepStatus.running,
            started_at=datetime.now(UTC),
        )
        await self._persist(record)
        return record

    async def _fail_step(self, record: RunStep, message: str) -> None:
        record.status = StepStatus.failed
        record.error_message = message
        record.finished_at = datetime.now(UTC)
        await self._guard.flush()

    async def _mark_skipped(self, step: PlanStep) -> None:
        await self._persist(
            RunStep(
                run_id=self._run_id,
                agent_key=step.agent_key,
                step_key=step.step_key,
                objective=step.objective[:4000],
                depends_on=step.depends_on,
                status=StepStatus.skipped,
                error_message="Пропущен: не выполнены зависимости",
            )
        )
        await self._publisher.emit(
            EventType.agent_finished,
            {
                "step_key": step.step_key,
                "agent_key": step.agent_key,
                "status": "skipped",
            },
            step_key=step.step_key,
            agent_key=step.agent_key,
        )

    async def _persist(self, record: RunStep) -> None:
        """Сохраняет запись шага. Шаги волны идут параллельно — только через guard."""

        async def operation(session: Any) -> None:
            session.add(record)
            await session.flush()

        await self._guard.run(operation)

    async def _warn_if_near_limit(self) -> None:
        """Предупреждает пользователя, когда запуск подходит к лимиту."""
        warning = self._budget.should_warn()
        if warning is None:
            return
        message = (
            "Запуск израсходовал большую часть бюджета"
            if warning == "cost"
            else "Запуск приближается к лимиту времени"
        )
        await self._publisher.emit(
            EventType.budget_warning,
            {
                "kind": warning,
                "message": message,
                "used_percent": self._budget.cost_used_percent,
            },
        )
