"""Движок диалога: один ход Alex.

Модель поведения — агентный цикл, как в CLI-ассистентах для разработки, только
предметная область другая. Alex получает сообщение пользователя вместе с
историей диалога и работает в цикле:

    ┌─────────────────────────────────────────────────────────┐
    │ история диалога + сообщение пользователя                │
    │        ↓                                                │
    │   поток текста Alex ──▶ пользователю (message_delta)    │
    │        ↓                                                │
    │   нужны инструменты? ── нет ──▶ ход завершён            │
    │        │ да                                             │
    │        ↓                                                │
    │   параллельное выполнение:                              │
    │     • delegate_to_agent → специализированный агент      │
    │     • update_plan       → todo-лист в UI                │
    │     • web_search / knowledge_search                     │
    │     • create_document   → PDF/Markdown артефакт         │
    │        ↓                                                │
    │   результаты возвращаются в диалог ──▶ новая итерация   │
    └─────────────────────────────────────────────────────────┘

Alex — единственный агент, который видит диалог. Специализированные агенты
получают только формулировку задачи и нужный контекст: это сохраняет их
фокус, снижает стоимость и не даёт инъекции из одной ветки заражать другие.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.context import BusinessContext, RunMemory
from app.ai.agents.conversation_memory import ConversationMemory
from app.ai.agents.guardrails import UNTRUSTED_CONTRACT, scan_agent_output
from app.ai.agents.repository import AgentRepository, LoadedAgent
from app.ai.agents.runtime import AgentRuntime, AgentTask
from app.ai.events.publisher import RunEventPublisher
from app.ai.events.types import EventType
from app.ai.llm.gateway import BudgetExhausted, LLMGateway
from app.ai.orchestration.budget import BudgetExceeded, RunBudget
from app.ai.orchestration.executor import ExecutionOutcome, PlanExecutor
from app.ai.orchestration.plan import ExecutionPlan, PlanValidator
from app.ai.providers.base import ChatMessage, CompletionRequest, Role, ToolCall
from app.ai.tools.base import BaseTool, ToolContext
from app.ai.tools.delegation import (
    CreateDocumentTool,
    DelegateToAgentTool,
    DelegationOutcome,
    DelegationRequest,
    UpdatePlanTool,
)
from app.ai.tools.workflow import RunWorkflowTool
from app.core.errors import ExternalServiceError
from app.core.logging import get_logger
from app.db.models import Message, Run, RunStep, StepStatus

log = get_logger(__name__)

#: Максимум итераций агентного цикла Alex за один ход.
MAX_TURN_ITERATIONS = 12
#: Одновременно работающих субагентов.
MAX_PARALLEL_DELEGATIONS = 4
MAX_TOOL_RESULT_CHARS = 16_000


ALEX_OPERATING_GUIDE = """КАК ТЫ РАБОТАЕШЬ

Ты общаешься с пользователем в чате проекта и помнишь всю историю диалога.
Ты — не форма для заполнения и не генератор отчётов по кнопке. Ты — партнёр,
который разбирается в бизнесе пользователя и доводит задачи до результата.

Правила ведения диалога:
1. Если задача понятна — начинай работать, не переспрашивай очевидное.
2. Если задача сформулирована размыто и от ответа зависит результат — задай
   1-3 уточняющих вопроса и дождись ответа. Не выдумывай вводные за пользователя.
3. На короткие вопросы отвечай коротко и сам. Не привлекай агентов ради
   ответа, который ты знаешь.
4. Прежде чем делать объёмную работу, кратко скажи, что собираешься сделать.

Когда привлекать специализированных агентов (`delegate_to_agent`):
* задача требует глубокой проработки в конкретной области (анализ рынка,
  финмодель, стратегия, конкуренты, MVP и т.д.);
* нужно несколько независимых направлений одновременно — вызови нескольких
  агентов сразу в одном ответе, они отработают параллельно;
* НЕ делегируй, если сам можешь ответить за один абзац.

Формулируя задачу агенту, помни: агент НЕ видит диалог. Передай в `objective`
и `context_hint` всё необходимое — рынок, продукт, цифры, ограничения,
результаты предыдущих агентов.

План работы (`update_plan`):
* создавай для задач из 3+ этапов, чтобы пользователь видел, что происходит;
* обновляй статусы по мере выполнения;
* для коротких ответов план не нужен.

Документы (`create_document`):
* создавай, когда результат объёмный и его нужно сохранить или отправить;
* в чате при этом оставляй короткое резюме, а не весь документ.

Стиль: по-деловому, конкретно, с цифрами и сроками. Без воды и канцелярита.
Честно говори, если данных не хватает или уверенность низкая."""


@dataclass(slots=True)
class TurnResult:
    """Итог одного хода Alex."""

    content: str
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    agents_used: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    iterations: int = 0


class CancellationToken:
    """Проверка запроса на отмену хода.

    Флаг ставится в Redis из API-инстанса, а проверяется в воркере между
    итерациями — так отмена работает мгновенно и без опроса БД.
    """

    def __init__(self, redis: Any, run_id: UUID) -> None:
        self._redis = redis
        self._key = f"run:cancel:{run_id}"

    async def is_cancelled(self) -> bool:
        try:
            return bool(await self._redis.get(self._key))
        except Exception:  # noqa: BLE001 - недоступность Redis не отменяет ход
            return False

    async def request(self, ttl_seconds: int = 3600) -> None:
        await self._redis.setex(self._key, ttl_seconds, "1")

    async def clear(self) -> None:
        try:
            await self._redis.delete(self._key)
        except Exception:  # noqa: BLE001
            return


class TurnCancelled(Exception):
    """Пользователь остановил выполнение хода."""


class ConversationEngine:
    """Выполняет один ход Alex в диалоге проекта."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        gateway: LLMGateway,
        publisher: RunEventPublisher,
        repository: AgentRepository,
        memory: ConversationMemory,
        budget: RunBudget,
        cancellation: CancellationToken,
        document_builder: Any,
    ) -> None:
        self._session = session
        self._gateway = gateway
        self._publisher = publisher
        self._repository = repository
        self._conversation = memory
        self._budget = budget
        self._cancellation = cancellation
        self._document_builder = document_builder

        self._run_memory = RunMemory()
        self._artifacts: list[dict[str, Any]] = []
        self._agents_used: list[str] = []
        self._delegation_semaphore = asyncio.Semaphore(MAX_PARALLEL_DELEGATIONS)
        self._specialists: dict[str, LoadedAgent] = {}
        self._step_counter = 0
        self._current_plan: list[dict[str, str]] = []
        self._business: BusinessContext | None = None

    async def run_turn(
        self,
        *,
        run: Run,
        business: BusinessContext,
        user_message: Message,
        assistant_message: Message,
    ) -> TurnResult:
        """Обрабатывает сообщение пользователя и формирует ответ Alex."""
        self._business = business
        alex = await self._repository.load_alex()
        specialists = await self._repository.load_active_specialists()
        self._specialists = {agent.record.key: agent for agent in specialists}

        tools = self._build_alex_tools(alex, specialists, run)
        history = await self._conversation.load(run.project_id)
        messages = self._build_initial_messages(alex, business, history, user_message)

        tool_context = ToolContext(
            run_id=run.id,
            company_id=run.company_id,
            project_id=run.project_id,
            agent_key=alex.definition.key,
            step_key="alex",
            knowledge_base_ids=alex.knowledge_base_ids,
        )

        await self._publisher.emit(
            EventType.message_started,
            {"message_id": str(assistant_message.id), "agent_key": alex.definition.key},
            agent_key=alex.definition.key,
        )

        segments: list[str] = []
        iterations = 0

        for iteration in range(1, MAX_TURN_ITERATIONS + 1):
            iterations = iteration
            await self._assert_can_continue()

            result = await self._stream_assistant_turn(alex, messages, tools, assistant_message.id)
            if result.content.strip():
                segments.append(result.content.strip())

            if not result.wants_tools:
                break

            messages.append(
                ChatMessage(
                    role=Role.assistant,
                    content=result.content,
                    tool_calls=result.tool_calls,
                )
            )
            tool_messages = await self._execute_tool_calls(result.tool_calls, tools, tool_context)
            messages.extend(tool_messages)
        else:
            log.warning("turn_iterations_exhausted", run_id=str(run.id))
            notice = (
                "\n\nЯ дошёл до лимита действий в этом ходе. Скажите, продолжить ли работу — "
                "и я двинусь дальше с того места, где остановился."
            )
            # Отправляем как дельту, а не только в итоговый текст: пользователь
            # должен увидеть причину остановки сразу, и она должна остаться
            # в пайплайне хода.
            await self._flush_delta(assistant_message.id, notice)
            segments.append(notice)

        content, findings = scan_agent_output("\n\n".join(segments).strip())
        if findings:
            log.warning("alex_output_leak_blocked", run_id=str(run.id), rules=findings)

        return TurnResult(
            content=content
            or "Не удалось сформировать ответ. Попробуйте переформулировать запрос.",
            artifacts=self._artifacts,
            agents_used=self._agents_used,
            cost_usd=self._gateway.usage.cost_usd,
            iterations=iterations,
        )

    # --- Сборка контекста ---------------------------------------------------

    def _build_initial_messages(
        self,
        alex: LoadedAgent,
        business: BusinessContext,
        history: Any,
        user_message: Message,
    ) -> list[ChatMessage]:
        """Собирает диалог для модели: система → конспект → история → запрос."""
        system_parts = [
            alex.definition.system_prompt,
            ALEX_OPERATING_GUIDE,
            UNTRUSTED_CONTRACT,
            business.render(),
        ]
        if summary_block := history.render_summary_block():
            system_parts.append(summary_block)

        messages = [ChatMessage(role=Role.system, content="\n\n".join(system_parts))]
        messages.extend(history.messages)

        # Текущее сообщение пользователя уже входит в историю (оно сохранено
        # до старта хода), поэтому повторно не добавляется.
        return messages

    def _build_alex_tools(
        self, alex: LoadedAgent, specialists: list[LoadedAgent], run: Run
    ) -> dict[str, BaseTool]:
        """Набор инструментов Alex: свои из БД плюс оркестрационные."""
        tools: dict[str, BaseTool] = dict(alex.tools)

        catalog = [
            (agent.record.key, agent.record.name, agent.record.description[:200])
            for agent in specialists
        ]
        if catalog:
            tools["delegate_to_agent"] = DelegateToAgentTool(
                description=(
                    "Поручи задачу специализированному агенту. Агент не видит диалог — "
                    "опиши задачу полностью. Чтобы запустить несколько агентов "
                    "параллельно, сделай несколько вызовов в одном ответе."
                ),
                available_agents=catalog,
                dispatcher=self._dispatch_delegation,
            )

        if len(catalog) >= 2:
            tools["run_workflow"] = RunWorkflowTool(
                available_agents=catalog, runner=self._run_workflow
            )

        tools["update_plan"] = UpdatePlanTool(updater=self._update_plan)
        tools["create_document"] = CreateDocumentTool(builder=self._build_document)
        return tools

    async def _run_workflow(self, plan: ExecutionPlan, context: ToolContext) -> str:
        """Прогоняет граф задач волнами и возвращает сводку для Alex."""
        await self._assert_can_continue()

        validator = PlanValidator(
            available_agent_keys=set(self._specialists),
            max_steps=max(self._budget.max_steps - self._budget.steps_executed, 1),
        )
        validated = validator.validate(plan)

        await self._publisher.emit(
            EventType.plan_ready,
            {
                "strategy": validated.strategy,
                "steps": validated.to_payload()["steps"],
                "estimated_steps": validated.step_count,
            },
            agent_key="alex",
        )

        executor = PlanExecutor(
            session=self._session,
            gateway=self._gateway,
            publisher=self._publisher,
            budget=self._budget,
            run_id=context.run_id,
            company_id=context.company_id,
            project_id=context.project_id,
            agents=self._specialists,
            business=self._business_context_for(context),
            memory=self._run_memory,
        )
        outcome = await executor.execute(validated)

        for step_key in outcome.completed:
            result = self._run_memory.get(step_key)
            if result and result.agent_key not in self._agents_used:
                self._agents_used.append(result.agent_key)

        return self._render_workflow_summary(outcome)

    def _render_workflow_summary(self, outcome: ExecutionOutcome) -> str:
        """Готовит для Alex сводку с полными результатами выполненных шагов."""
        if not outcome.has_any_result:
            return "Ни один шаг workflow не удалось выполнить. Действуй по-другому."

        parts = [
            result.render_for_prompt(full=True)
            for key in outcome.completed
            if (result := self._run_memory.get(key)) is not None
        ]
        report = "\n\n".join(parts)

        if outcome.failed or outcome.skipped:
            report += (
                f"\n\nНе выполнены шаги: {', '.join(outcome.failed + outcome.skipped)}. "
                "Учти это в итоговом ответе."
            )
        return report

    # --- Агентный цикл ------------------------------------------------------

    async def _stream_assistant_turn(
        self,
        alex: LoadedAgent,
        messages: list[ChatMessage],
        tools: dict[str, BaseTool],
        message_id: UUID,
    ) -> Any:
        """Одна итерация: потоковая генерация ответа Alex."""
        request = CompletionRequest(
            model=alex.definition.binding.model_key,
            messages=messages,
            temperature=alex.definition.binding.temperature,
            max_output_tokens=alex.definition.binding.max_output_tokens,
            tools=[tool.to_spec() for tool in tools.values()],
        )

        final = None
        buffer: list[str] = []
        last_flush = time.monotonic()

        try:
            async for chunk in self._gateway.stream(
                request,
                alex.definition.binding,
                context="alex:turn",
                agent_key=alex.definition.key,
            ):
                if chunk.is_final:
                    final = chunk.final
                    break
                buffer.append(chunk.delta_text)
                # Дельты группируются: одно событие на каждый токен создало бы
                # избыточную нагрузку на Redis и на БД событий.
                if len(buffer) >= 12 or time.monotonic() - last_flush > 0.4:
                    await self._flush_delta(message_id, "".join(buffer))
                    buffer.clear()
                    last_flush = time.monotonic()
        except ExternalServiceError:
            if buffer:
                await self._flush_delta(message_id, "".join(buffer))
            raise

        if buffer:
            await self._flush_delta(message_id, "".join(buffer))

        if final is None:
            raise ExternalServiceError("Модель не вернула результат")
        return final

    async def _flush_delta(self, message_id: UUID, text: str) -> None:
        if not text:
            return
        await self._publisher.emit(
            EventType.message_delta, {"message_id": str(message_id), "text": text}
        )

    async def _execute_tool_calls(
        self,
        calls: list[ToolCall],
        tools: dict[str, BaseTool],
        context: ToolContext,
    ) -> list[ChatMessage]:
        """Выполняет вызовы инструментов, при возможности — параллельно."""
        results = await asyncio.gather(
            *(self._execute_single_tool(call, tools, context) for call in calls),
            return_exceptions=True,
        )

        messages: list[ChatMessage] = []
        for call, result in zip(calls, results, strict=True):
            if isinstance(result, TurnCancelled | BudgetExceeded | BudgetExhausted):
                raise result
            if isinstance(result, BaseException):
                log.warning("alex_tool_failed", tool=call.name, error=str(result))
                content = "Инструмент завершился с ошибкой. Продолжай без его результата."
            else:
                content = result
            messages.append(
                ChatMessage(
                    role=Role.tool,
                    content=content[:MAX_TOOL_RESULT_CHARS],
                    tool_call_id=call.id,
                    name=call.name,
                )
            )
        return messages

    async def _execute_single_tool(
        self, call: ToolCall, tools: dict[str, BaseTool], context: ToolContext
    ) -> str:
        """Выполняет один инструмент с публикацией событий."""
        tool = tools.get(call.name)
        if tool is None:
            return f"Инструмент «{call.name}» недоступен."

        # Делегирование публикует собственные события — дублировать не нужно.
        emit_tool_events = call.name != "delegate_to_agent"

        if emit_tool_events:
            await self._publisher.emit(
                EventType.tool_started,
                {
                    "call_id": call.id,
                    "agent_key": "alex",
                    "tool_key": call.name,
                    "tool_name": tool.name,
                    "display_input": tool.display_input(call.arguments),
                },
                agent_key="alex",
            )

        started = time.monotonic()
        try:
            result = await asyncio.wait_for(
                tool.execute(call.arguments, context),
                timeout=float(tool.config.get("timeout_seconds", 120)),
            )
        except TimeoutError:
            if emit_tool_events:
                await self._emit_tool_finished(call, "timeout", "Превышено время ожидания", started)
            return "Инструмент не ответил вовремя."

        if result.cost_usd:
            self._budget.register_cost(result.cost_usd)
            # Инструмент обратился к провайдеру сам — стоимость учитывается
            # и списывается с баланса компании так же, как вызов модели.
            await self._gateway.record_tool_cost(
                tool_key=call.name, cost_usd=result.cost_usd, agent_key="alex"
            )

        if emit_tool_events:
            await self._emit_tool_finished(
                call,
                "ok" if result.success else "failed",
                result.summary,
                started,
                sources=result.sources,
            )
        return result.content

    async def _emit_tool_finished(
        self,
        call: ToolCall,
        status: str,
        summary: str,
        started: float,
        *,
        sources: list[dict[str, str]] | None = None,
    ) -> None:
        await self._publisher.emit(
            EventType.tool_finished,
            {
                "call_id": call.id,
                "agent_key": "alex",
                "tool_key": call.name,
                "status": status,
                "summary": summary,
                "sources": sources or [],
                "duration_seconds": round(time.monotonic() - started, 2),
            },
            agent_key="alex",
        )

    # --- Делегирование ------------------------------------------------------

    async def _dispatch_delegation(
        self, request: DelegationRequest, context: ToolContext
    ) -> DelegationOutcome:
        """Выполняет поручение специализированному агенту."""
        async with self._delegation_semaphore:
            await self._assert_can_continue()
            self._budget.register_step()

            loaded = self._specialists.get(request.agent_key)
            if loaded is None:
                return DelegationOutcome(
                    agent_key=request.agent_key,
                    agent_name=request.agent_key,
                    summary="Агент недоступен",
                    content="",
                    success=False,
                )

            definition = loaded.definition
            self._step_counter += 1
            step_key = f"{request.agent_key}_{self._step_counter}"
            step = await self._create_step_record(context.run_id, step_key, loaded, request)

            await self._publisher.emit(
                EventType.delegation_started,
                {
                    "step_key": step_key,
                    "agent_key": definition.key,
                    "agent_name": definition.name,
                    "objective": request.objective,
                    "avatar_url": definition.avatar_url,
                },
                step_key=step_key,
                agent_key=definition.key,
            )

            runtime = AgentRuntime(
                gateway=self._gateway,
                publisher=self._publisher,
                tools=loaded.tools,
                tool_context=ToolContext(
                    run_id=context.run_id,
                    company_id=context.company_id,
                    project_id=context.project_id,
                    agent_key=definition.key,
                    step_key=step_key,
                    knowledge_base_ids=loaded.knowledge_base_ids,
                ),
                tool_call_limits=loaded.tool_call_limits,
            )

            started = time.monotonic()
            cost_before = self._gateway.usage.cost_usd
            objective = request.objective
            if request.context_hint:
                objective = f"{objective}\n\nКОНТЕКСТ ОТ ALEX:\n{request.context_hint}"

            try:
                outcome = await runtime.run(
                    definition,
                    AgentTask(step_key=step_key, objective=objective, depends_on=[], parameters={}),
                    self._business_context_for(context),
                    self._run_memory,
                )
            except (BudgetExceeded, BudgetExhausted):
                await self._finish_step(step, StepStatus.failed, "Исчерпан бюджет запуска")
                raise
            except Exception as exc:  # noqa: BLE001 - падение агента не рушит ход
                log.warning("delegation_failed", agent=request.agent_key, error=str(exc))
                await self._finish_step(step, StepStatus.failed, str(exc)[:500])
                await self._publisher.emit(
                    EventType.delegation_finished,
                    {
                        "step_key": step_key,
                        "agent_key": definition.key,
                        "agent_name": definition.name,
                        "status": "failed",
                        "summary": "Агент не смог выполнить задачу",
                        "duration_seconds": round(time.monotonic() - started, 2),
                    },
                    step_key=step_key,
                    agent_key=definition.key,
                )
                return DelegationOutcome(
                    agent_key=definition.key,
                    agent_name=definition.name,
                    summary="Агент не смог выполнить задачу",
                    content="",
                    success=False,
                )

            spent = self._gateway.usage.cost_usd - cost_before
            self._budget.register_cost(spent)
            self._run_memory.add(outcome)
            if definition.key not in self._agents_used:
                self._agents_used.append(definition.key)

            step.status = StepStatus.completed
            step.summary = outcome.summary
            step.output = {
                "content": outcome.content,
                "highlights": outcome.highlights,
                "data": outcome.data,
            }
            step.cost_usd = round(spent, 6)
            step.finished_at = datetime.now(UTC)
            await self._session.flush()

            duration = round(time.monotonic() - started, 2)
            # Результат публикуется отдельным событием: в таймлайне это то, что
            # агент «сказал» — резюме и ключевые выводы, а не факт завершения.
            await self._publisher.emit(
                EventType.agent_result,
                {
                    "step_key": step_key,
                    "agent_key": definition.key,
                    "summary": outcome.summary,
                    "highlights": outcome.highlights,
                },
                step_key=step_key,
                agent_key=definition.key,
            )
            await self._publisher.emit(
                EventType.delegation_finished,
                {
                    "step_key": step_key,
                    "agent_key": definition.key,
                    "agent_name": definition.name,
                    "status": "completed",
                    "summary": outcome.summary,
                    "duration_seconds": duration,
                },
                step_key=step_key,
                agent_key=definition.key,
            )
            return DelegationOutcome(
                agent_key=definition.key,
                agent_name=definition.name,
                summary=outcome.summary,
                content=outcome.content,
            )

    async def _create_step_record(
        self, run_id: UUID, step_key: str, loaded: LoadedAgent, request: DelegationRequest
    ) -> RunStep:
        step = RunStep(
            run_id=run_id,
            agent_id=loaded.record.id,
            agent_key=loaded.record.key,
            step_key=step_key,
            position=self._step_counter,
            objective=request.objective[:4000],
            status=StepStatus.running,
            started_at=datetime.now(UTC),
        )
        self._session.add(step)
        await self._session.flush()
        return step

    async def _finish_step(self, step: RunStep, status: str, error: str | None) -> None:
        step.status = status
        step.error_message = error
        step.finished_at = datetime.now(UTC)
        await self._session.flush()

    def _business_context_for(self, context: ToolContext) -> BusinessContext:
        """Бизнес-контекст хода, зафиксированный при старте."""
        if self._business is None:
            raise RuntimeError("Бизнес-контекст не установлен")
        return self._business

    # --- Вспомогательные операции ------------------------------------------

    async def _update_plan(self, items: list[dict[str, str]], note: str) -> None:
        """Сохраняет план хода и публикует его пользователю."""
        self._current_plan = items
        await self._publisher.emit(
            EventType.plan_updated,
            {"steps": items, "reason": note},
            agent_key="alex",
        )

    @property
    def current_plan(self) -> list[dict[str, str]]:
        return self._current_plan

    async def _build_document(self, title: str, content: str, kind: str) -> dict[str, Any]:
        """Создаёт артефакт и публикует его пользователю."""
        artifact = await self._document_builder(title=title, content=content, kind=kind)
        self._artifacts.append(artifact)
        await self._publisher.emit(EventType.artifact_ready, artifact)
        return artifact

    async def _assert_can_continue(self) -> None:
        """Проверяет отмену и бюджет перед каждым значимым действием."""
        if await self._cancellation.is_cancelled():
            raise TurnCancelled("Выполнение остановлено пользователем")
        self._budget.check_all()
