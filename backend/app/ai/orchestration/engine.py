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

Два инварианта надёжности, которые обязан соблюдать этот модуль:

  * **ход всегда заканчивается.** Каждый этап проходит через
    `_assert_can_continue`: остановка пользователем, дедлайн и бюджет
    проверяются перед любым значимым действием, а потоковая генерация — ещё и
    на каждом фрагменте ответа;
  * **работа с БД сериализована.** Делегирования идут параллельно, но одна
    сессия не выдерживает одновременных операций, поэтому любое обращение к
    ней проходит через `SessionGuard`.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.ai.agents.alex import render_team_catalog
from app.ai.agents.context import BusinessContext, RunMemory
from app.ai.agents.conversation_memory import ConversationHistory, ConversationMemory
from app.ai.agents.guardrails import UNTRUSTED_CONTRACT, scan_agent_output
from app.ai.agents.repository import AgentRepository, LoadedAgent
from app.ai.agents.runtime import AgentRuntime, AgentTask
from app.ai.events.publisher import RunEventPublisher
from app.ai.events.types import EventType
from app.ai.llm.gateway import BudgetExhausted, LLMGateway
from app.ai.orchestration.budget import BudgetExceeded, RunBudget
from app.ai.orchestration.cancellation import TurnCancelled, TurnControl
from app.ai.orchestration.executor import ExecutionOutcome, PlanExecutor
from app.ai.orchestration.plan import ExecutionPlan, PlanValidator
from app.ai.providers.base import ChatMessage, CompletionRequest, CompletionResult, Role, ToolCall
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
from app.db.session import SessionGuard

log = get_logger(__name__)

#: Максимум итераций агентного цикла Alex за один ход.
MAX_TURN_ITERATIONS = 12
#: Одновременно работающих субагентов.
MAX_PARALLEL_DELEGATIONS = 4
MAX_TOOL_RESULT_CHARS = 16_000
#: Сколько раз повторяется потоковый вызов, если он оборвался до первого токена.
MAX_STREAM_ATTEMPTS = 3
#: Инструменты, которые публикуют собственные события процесса.
SELF_REPORTING_TOOLS = frozenset({"delegate_to_agent", "run_workflow"})


ALEX_OPERATING_GUIDE = """КАК ТЫ РАБОТАЕШЬ

Ты общаешься с пользователем в чате проекта и помнишь всю историю диалога.
Ты — не форма для заполнения и не генератор отчётов по кнопке. Ты — партнёр,
который разбирается в бизнесе пользователя и доводит задачи до результата.

У тебя есть команда специализированных агентов (список ниже). Твоя главная
работа — не отвечать за них, а правильно поставить им задачу и свести
результаты в решение.

ГЛАВНОЕ ПРАВИЛО: ПРОФИЛЬНУЮ РАБОТУ ДЕЛАЕТ ПРОФИЛЬНЫЙ АГЕНТ
Вызывай `delegate_to_agent`, как только запрос требует содержательной работы:
исследования, анализа, расчётов, стратегии, проектирования, планирования,
подготовки документа или проверки гипотезы. Это норма, а не крайняя мера, и
для этого не нужно отдельное разрешение пользователя — он уже попросил
результат.

Отвечай сам, БЕЗ агентов, только в этих случаях:
1. приветствие, благодарность, организационная реплика;
2. уточняющий вопрос к пользователю, без которого работу не поставить;
3. ответ целиком содержится в истории диалога или в уже полученных
   результатах агентов (пояснить, сократить, переформулировать);
4. вопрос о самой платформе, твоих возможностях или составе команды.
Во всех остальных случаях — делегируй. Сомневаешься — делегируй.

КАК ДЕЛЕГИРОВАТЬ
* Несколько независимых направлений — несколько вызовов `delegate_to_agent`
  в ОДНОМ ответе: они отработают параллельно и сэкономят время пользователя.
* Зависимые шаги — сначала первый агент, затем следующий, которому ты
  передашь его выводы в `context_hint`.
* Агент НЕ видит диалог. В `objective` опиши задачу целиком, в `context_hint`
  положи факты: рынок, продукт, цифры, ограничения, выводы прошлых агентов.
* Не пересказывай работу агента дословно. Синтезируй: что это значит для
  бизнеса пользователя, что делать дальше, где риск.
* Если агент не справился — скажи об этом честно и предложи другой путь,
  а не выдумывай результат за него.

ПЕРЕД ДЕЛЕГИРОВАНИЕМ
Одной-двумя фразами скажи пользователю, что собираешься сделать и кого
привлекаешь. Не проси разрешения — просто начинай работать.

ПЛАН РАБОТЫ (`update_plan`)
* создавай для задач из 3+ этапов, чтобы пользователь видел ход работы;
* обновляй статусы по мере выполнения;
* для коротких ответов план не нужен.

ДОКУМЕНТЫ (`create_document`)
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
    cost_rub: float = 0.0
    iterations: int = 0


@dataclass(slots=True)
class _StreamOutcome:
    """Результат одной итерации потоковой генерации."""

    result: CompletionResult
    emitted_text: bool


class _StreamFailed(Exception):
    """Потоковый вызов оборвался.

    Несёт признак «часть ответа уже ушла пользователю»: он решает, можно ли
    повторить вызов, не показав кусок текста дважды.
    """

    def __init__(self, cause: ExternalServiceError, *, emitted: bool) -> None:
        super().__init__(cause.message)
        self.cause = cause
        self.emitted = emitted


class ConversationEngine:
    """Выполняет один ход Alex в диалоге проекта."""

    def __init__(
        self,
        *,
        guard: SessionGuard,
        gateway: LLMGateway,
        publisher: RunEventPublisher,
        repository: AgentRepository,
        memory: ConversationMemory,
        budget: RunBudget,
        control: TurnControl,
        document_builder: Any,
    ) -> None:
        self._guard = guard
        self._gateway = gateway
        self._publisher = publisher
        self._repository = repository
        self._conversation = memory
        self._budget = budget
        self._control = control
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
        messages = self._build_initial_messages(alex, specialists, business, history, user_message)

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
        await self._publisher.planning("Alex разбирает задачу", stage="analyzing")

        segments: list[str] = []
        iterations = 0

        for iteration in range(1, MAX_TURN_ITERATIONS + 1):
            iterations = iteration
            await self._assert_can_continue()

            outcome = await self._stream_assistant_turn(alex, messages, tools, assistant_message.id)
            result = outcome.result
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
            await self._announce_tools(result.tool_calls)
            tool_messages = await self._execute_tool_calls(result.tool_calls, tools, tool_context)
            messages.extend(tool_messages)
            await self._publisher.planning("Alex сводит результаты", stage="synthesizing")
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
            content=content or self._fallback_content(),
            artifacts=self._artifacts,
            agents_used=self._agents_used,
            cost_rub=self._gateway.usage.cost_rub,
            iterations=iterations,
        )

    def _fallback_content(self) -> str:
        """Ответ на случай, когда модель не дала ни текста, ни результата.

        Пустой пузырь в чате выглядит как поломка, поэтому вместо него
        показывается то, что известно точно: работали агенты или нет.
        """
        if self._agents_used:
            return (
                "Агенты отработали, но собрать итоговый ответ не удалось. "
                "Результаты их работы раскрываются в карточках выше — "
                "попросите меня свести их, и я повторю."
            )
        return "Не удалось сформировать ответ. Попробуйте переформулировать запрос."

    # --- Сборка контекста ---------------------------------------------------

    def _build_initial_messages(
        self,
        alex: LoadedAgent,
        specialists: list[LoadedAgent],
        business: BusinessContext,
        history: ConversationHistory,
        user_message: Message,
    ) -> list[ChatMessage]:
        """Собирает диалог для модели: система → конспект → история → запрос.

        Каталог команды кладётся в системную часть, а не только в схему
        инструмента: Alex должен знать, кого он может привлечь, ещё до того,
        как решит делегировать. Без этого модель по умолчанию отвечает сама.
        """
        system_parts = [
            alex.definition.system_prompt,
            ALEX_OPERATING_GUIDE,
            render_team_catalog(self._repository.build_capability_catalog(specialists)),
            UNTRUSTED_CONTRACT,
            business.render(),
        ]
        if summary_block := history.render_summary_block():
            system_parts.append(summary_block)

        messages = [
            ChatMessage(
                role=Role.system, content="\n\n".join(part for part in system_parts if part)
            )
        ]
        messages.extend(history.messages)

        # Обычно запрос пользователя уже в истории: он сохраняется до старта
        # хода. Но если он туда не попал (вытеснен окном истории, свёрнут в
        # конспект между сохранением и стартом), модель осталась бы без самой
        # задачи и отвечала бы на предыдущую реплику. Проверка дешевле, чем
        # разбирательство «почему Alex ответил не на то».
        if user_message.id not in history.message_ids:
            log.warning("trigger_message_missing_in_history", message_id=str(user_message.id))
            messages.append(ConversationMemory.render_message(user_message))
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
                    "Поручи задачу специализированному агенту команды. Это основной способ "
                    "делать содержательную работу: анализ, расчёты, исследование, стратегию, "
                    "проектирование, планирование, подготовку документа. Агент не видит диалог — "
                    "опиши задачу полностью. Чтобы запустить несколько агентов параллельно, "
                    "сделай несколько вызовов в одном ответе."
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
            guard=self._guard,
            gateway=self._gateway,
            publisher=self._publisher,
            budget=self._budget,
            control=self._control,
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
    ) -> _StreamOutcome:
        """Одна итерация: потоковая генерация ответа Alex.

        Обрыв соединения до первого токена повторяется: пользователь ещё
        ничего не увидел, дублирования текста не будет. После первого токена
        повтор запрещён — он выдал бы половину ответа дважды.
        """
        request = CompletionRequest(
            model=alex.definition.binding.model_key,
            messages=messages,
            temperature=alex.definition.binding.temperature,
            max_output_tokens=alex.definition.binding.max_output_tokens,
            tools=[tool.to_spec() for tool in tools.values()],
        )

        for attempt in range(1, MAX_STREAM_ATTEMPTS + 1):
            await self._assert_can_continue()
            try:
                return await self._stream_once(request, alex, message_id)
            except _StreamFailed as failure:
                if failure.emitted or attempt == MAX_STREAM_ATTEMPTS:
                    raise failure.cause from failure
                log.warning("alex_stream_retry", attempt=attempt, error=str(failure))
                await asyncio.sleep(1.5 * attempt)

        raise ExternalServiceError("Модель не вернула результат")

    async def _stream_once(
        self, request: CompletionRequest, alex: LoadedAgent, message_id: UUID
    ) -> _StreamOutcome:
        """Один потоковый вызов модели с отправкой дельт пользователю."""
        final: CompletionResult | None = None
        buffer: list[str] = []
        emitted = False
        last_flush = time.monotonic()

        try:
            async for chunk in self._gateway.stream(
                request,
                alex.definition.binding,
                context="alex:turn",
                agent_key=alex.definition.key,
            ):
                # Остановка проверяется на каждом фрагменте: во время длинного
                # ответа это единственная точка, где ход вообще что-то делает.
                self._control.raise_if_stopped()

                if chunk.is_final:
                    final = chunk.final
                    break
                buffer.append(chunk.delta_text)
                # Дельты группируются: одно событие на каждый токен создало бы
                # избыточную нагрузку на Redis и на БД событий.
                if len(buffer) >= 12 or time.monotonic() - last_flush > 0.4:
                    await self._flush_delta(message_id, "".join(buffer))
                    emitted = True
                    buffer.clear()
                    last_flush = time.monotonic()
        except ExternalServiceError as exc:
            if buffer:
                await self._flush_delta(message_id, "".join(buffer))
                emitted = True
            raise _StreamFailed(exc, emitted=emitted) from exc

        if buffer:
            await self._flush_delta(message_id, "".join(buffer))
            emitted = True

        if final is None:
            raise _StreamFailed(
                ExternalServiceError("Модель не вернула результат"), emitted=emitted
            )
        if final.finish_reason == "length":
            log.warning("alex_response_truncated", model=final.model)
        return _StreamOutcome(result=final, emitted_text=emitted)

    async def _flush_delta(self, message_id: UUID, text: str) -> None:
        if not text:
            return
        await self._publisher.emit(
            EventType.message_delta, {"message_id": str(message_id), "text": text}
        )

    async def _announce_tools(self, calls: list[ToolCall]) -> None:
        """Показывает пользователю, чем система занята прямо сейчас."""
        names = [
            str(call.arguments.get("agent_key") or "").strip()
            for call in calls
            if call.name == "delegate_to_agent"
        ]
        agents = [
            self._specialists[key].definition.name for key in names if key in self._specialists
        ]
        if agents:
            message = "Работают агенты: " + ", ".join(agents)
        else:
            message = "Alex работает с инструментами"
        await self._publisher.planning(message, stage="executing")

    async def _execute_tool_calls(
        self,
        calls: list[ToolCall],
        tools: dict[str, BaseTool],
        context: ToolContext,
    ) -> list[ChatMessage]:
        """Выполняет вызовы инструментов, при возможности — параллельно.

        Ответ обязан быть у каждого вызова: модель, не получившая результат на
        один из своих `tool_call`, ломает протокол диалога и на следующей
        итерации получает ошибку провайдера.
        """
        results = await asyncio.gather(
            *(self._execute_single_tool(call, tools, context) for call in calls),
            return_exceptions=True,
        )

        messages: list[ChatMessage] = []
        fatal: BaseException | None = None
        for call, result in zip(calls, results, strict=True):
            if isinstance(result, TurnCancelled | BudgetExceeded | BudgetExhausted):
                fatal = fatal or result
                content = "Работа остановлена."
            elif isinstance(result, BaseException):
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

        if fatal is not None:
            raise fatal
        return messages

    async def _execute_single_tool(
        self, call: ToolCall, tools: dict[str, BaseTool], context: ToolContext
    ) -> str:
        """Выполняет один инструмент с публикацией событий."""
        tool = tools.get(call.name)
        if tool is None:
            available = ", ".join(sorted(tools)) or "нет"
            return f"Инструмент «{call.name}» недоступен. Доступны: {available}."

        # Делегирование и workflow публикуют собственные события — дублировать
        # их карточкой инструмента не нужно.
        emit_tool_events = call.name not in SELF_REPORTING_TOOLS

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
                timeout=self._tool_timeout(tool),
            )
        except TimeoutError:
            if emit_tool_events:
                await self._emit_tool_finished(call, "timeout", "Превышено время ожидания", started)
            return "Инструмент не ответил вовремя."

        if result.cost_rub:
            self._budget.register_cost(result.cost_rub)
            # Инструмент обратился к провайдеру сам — стоимость учитывается
            # и списывается с баланса компании так же, как вызов модели.
            await self._gateway.record_tool_cost(
                tool_key=call.name, cost_rub=result.cost_rub, agent_key="alex"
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

    def _tool_timeout(self, tool: BaseTool) -> float:
        """Таймаут вызова инструмента, но не дольше остатка времени хода.

        Иначе инструмент со своим щедрым таймаутом пережил бы весь ход, и
        остановка ждала бы его завершения.
        """
        configured = float(tool.config.get("timeout_seconds", 120))
        if tool.name in SELF_REPORTING_TOOLS:
            # Делегирование ограничено таймаутом самого агента и бюджетом хода.
            configured = max(configured, float(self._budget.agent_timeout_seconds) + 30.0)
        return max(min(configured, self._budget.remaining_seconds), 1.0)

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
                control=self._control,
            )

            started = time.monotonic()
            cost_before = self._gateway.usage.cost_rub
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
            except (BudgetExceeded, BudgetExhausted, TurnCancelled, asyncio.CancelledError):
                # Снятие задачи — тоже исход, и шаг обязан его отразить: иначе
                # запись останется «выполняется» навсегда, а в пайплайне хода
                # агент будет вечно крутиться. Закрытие делается по мере
                # возможности: прерванной корутине могут не дать доработать.
                await self._close_interrupted_step(step, step_key, definition, started)
                raise
            except Exception as exc:  # noqa: BLE001 - падение агента не рушит ход
                log.warning("delegation_failed", agent=request.agent_key, error=str(exc))
                await self._finish_step(step, StepStatus.failed, str(exc)[:500])
                await self._emit_delegation_finished(
                    step_key, definition, "failed", "Агент не смог выполнить задачу", started
                )
                return DelegationOutcome(
                    agent_key=definition.key,
                    agent_name=definition.name,
                    summary="Агент не смог выполнить задачу",
                    content="",
                    success=False,
                )

            spent = self._gateway.usage.cost_rub - cost_before
            self._budget.register_cost(spent)
            self._run_memory.add(outcome)
            if definition.key not in self._agents_used:
                self._agents_used.append(definition.key)

            await self._complete_step(step, outcome, spent)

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
            await self._emit_delegation_finished(
                step_key, definition, "completed", outcome.summary, started
            )
            return DelegationOutcome(
                agent_key=definition.key,
                agent_name=definition.name,
                summary=outcome.summary,
                content=outcome.content,
            )

    async def _close_interrupted_step(
        self, step: RunStep, step_key: str, definition: Any, started: float
    ) -> None:
        """Отмечает прерванный шаг. Сбой самой отметки не должен ничего рушить."""
        try:
            await self._finish_step(step, StepStatus.failed, "Работа остановлена")
            await self._emit_delegation_finished(
                step_key, definition, "failed", "Работа остановлена", started
            )
        except Exception as exc:  # noqa: BLE001 - ход уже останавливается
            log.warning("interrupted_step_not_closed", step=step_key, error=str(exc))

    async def _emit_delegation_finished(
        self, step_key: str, definition: Any, status: str, summary: str, started: float
    ) -> None:
        await self._publisher.emit(
            EventType.delegation_finished,
            {
                "step_key": step_key,
                "agent_key": definition.key,
                "agent_name": definition.name,
                "status": status,
                "summary": summary,
                "duration_seconds": round(time.monotonic() - started, 2),
            },
            step_key=step_key,
            agent_key=definition.key,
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

        async def persist(session: Any) -> None:
            session.add(step)
            await session.flush()

        await self._guard.run(persist)
        return step

    async def _complete_step(self, step: RunStep, outcome: Any, spent: float) -> None:
        step.status = StepStatus.completed
        step.summary = outcome.summary
        step.output = {
            "content": outcome.content,
            "highlights": outcome.highlights,
            "data": outcome.data,
        }
        step.cost_rub = round(spent, 6)
        step.finished_at = datetime.now(UTC)
        await self._guard.flush()

    async def _finish_step(self, step: RunStep, status: str, error: str | None) -> None:
        step.status = status
        step.error_message = error
        step.finished_at = datetime.now(UTC)
        await self._guard.flush()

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
        """Проверяет остановку и бюджет перед каждым значимым действием."""
        self._control.raise_if_stopped()
        self._budget.check_all()
