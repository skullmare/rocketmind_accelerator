"""Рантайм специализированного агента.

Один класс исполняет **любого** агента: поведение задаётся записью в БД
(системный промпт, модель, инструменты, знания), а не подклассом. Именно это
делает систему расширяемой до сотен агентов без единой строки нового кода.

Цикл работы агента:

    системный промпт + контекст + задача шага
        ↓
    вызов модели  ──▶ модель просит инструмент? ──да──▶ выполнить, вернуть результат
        │                                                        │
        │◀───────────────────── следующая итерация ──────────────┘
        ↓ (нет)
    структурированный ответ → StepOutcome

Предохранители: лимит итераций, лимит вызовов инструмента, таймаут агента,
бюджет запуска (проверяется шлюзом LLM) и остановка хода (`TurnControl`).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.ai.agents.context import BusinessContext, RunMemory, StepOutcome
from app.ai.agents.guardrails import UNTRUSTED_CONTRACT, scan_agent_output, wrap_untrusted
from app.ai.events.publisher import RunEventPublisher
from app.ai.events.types import EventType
from app.ai.llm.gateway import LLMGateway, ModelBinding
from app.ai.providers.base import ChatMessage, CompletionRequest, Role, ToolCall
from app.ai.tools.base import BaseTool, ToolContext, ToolResult
from app.core.errors import ExternalServiceError
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_SUMMARY_CHARS = 400
MAX_TOOL_RESULT_CHARS = 12_000


@dataclass(slots=True)
class AgentDefinition:
    """Определение агента, загруженное из БД, в виде, удобном рантайму."""

    key: str
    name: str
    description: str
    system_prompt: str
    binding: ModelBinding
    max_tool_iterations: int
    timeout_seconds: int
    avatar_url: str | None = None
    output_contract: dict[str, Any] | None = None
    behavior: dict[str, Any] | None = None


@dataclass(slots=True)
class AgentTask:
    """Задача для агента в рамках одного шага плана."""

    step_key: str
    objective: str
    depends_on: list[str]
    parameters: dict[str, Any]


#: Формат, в котором агент обязан вернуть результат.
#: `summary` — безопасное для показа резюме, а не рассуждения модели.
RESPONSE_CONTRACT = """ФОРМАТ ОТВЕТА
Верни СТРОГО валидный JSON без markdown-обёртки:
{
  "summary": "Одно-два предложения о том, что сделано и какой главный вывод (до 300 символов)",
  "highlights": ["3-6 ключевых выводов, каждый — законченная мысль"],
  "content": "Основной результат в формате Markdown: структурированный, с заголовками, таблицами и цифрами",
  "data": {},
  "confidence": "high | medium | low",
  "open_questions": ["Что осталось неясным и требует уточнения"]
}
Поле "data" — машиночитаемые структурированные данные твоей работы (если применимо).
Не включай в ответ свои рассуждения о том, как ты пришёл к выводам."""


class StopCheck(Protocol):
    """Минимум, который рантайму нужен от наблюдателя за ходом.

    Агент не должен знать про Redis, кнопку «Остановить» и дедлайны — ему
    достаточно вопроса «работу ещё ждут?». Благодаря этому рантайм остаётся
    тестируемым без инфраструктуры.
    """

    def raise_if_stopped(self) -> None: ...


class _NeverStops:
    """Заглушка на случай запуска агента вне хода (тесты, служебные вызовы)."""

    def raise_if_stopped(self) -> None:
        return


class AgentRuntime:
    """Исполняет одного агента: диалог с моделью и вызовы инструментов."""

    def __init__(
        self,
        *,
        gateway: LLMGateway,
        publisher: RunEventPublisher,
        tools: dict[str, BaseTool],
        tool_context: ToolContext,
        tool_call_limits: dict[str, int],
        control: StopCheck | None = None,
    ) -> None:
        self._gateway = gateway
        self._publisher = publisher
        self._tools = tools
        self._tool_context = tool_context
        self._tool_call_limits = tool_call_limits
        self._tool_call_counts: dict[str, int] = {}
        self._control: StopCheck = control or _NeverStops()

    async def run(
        self,
        definition: AgentDefinition,
        task: AgentTask,
        business: BusinessContext,
        memory: RunMemory,
    ) -> StepOutcome:
        """Выполняет агента с таймаутом и возвращает результат шага."""
        try:
            return await asyncio.wait_for(
                self._run_inner(definition, task, business, memory),
                timeout=definition.timeout_seconds,
            )
        except TimeoutError as exc:
            raise ExternalServiceError(
                f"Агент «{definition.name}» превысил лимит времени ({definition.timeout_seconds} с)"
            ) from exc

    async def _run_inner(
        self,
        definition: AgentDefinition,
        task: AgentTask,
        business: BusinessContext,
        memory: RunMemory,
    ) -> StepOutcome:
        messages = self._build_messages(definition, task, business, memory)
        tool_specs = [tool.to_spec() for tool in self._tools.values()]
        tool_calls_made = 0

        for iteration in range(1, definition.max_tool_iterations + 1):
            # Остановка хода прерывает агента между шагами: продолжать работу,
            # результат которой уже никто не ждёт, значит жечь бюджет впустую.
            self._control.raise_if_stopped()
            result = await self._gateway.complete(
                CompletionRequest(
                    model=definition.binding.model_key,
                    messages=messages,
                    temperature=definition.binding.temperature,
                    max_output_tokens=definition.binding.max_output_tokens,
                    tools=tool_specs if definition.binding.supports_tools else [],
                ),
                definition.binding,
                context=f"agent:{definition.key}:step:{task.step_key}",
                agent_key=definition.key,
            )

            if not result.wants_tools:
                return self._build_outcome(definition, task, result.content)

            messages.append(
                ChatMessage(
                    role=Role.assistant, content=result.content, tool_calls=result.tool_calls
                )
            )
            for call in result.tool_calls:
                # Каждый вызов получает ответ, даже если ход остановлен: без
                # ответа на `tool_call` диалог с моделью становится невалидным.
                tool_message = await self._execute_tool(definition, task, call)
                messages.append(tool_message)
                tool_calls_made += 1
            self._control.raise_if_stopped()

            await self._publisher.progress(
                task.step_key,
                definition.key,
                f"Обработка результатов инструментов (шаг {iteration})",
            )

        # Лимит итераций исчерпан — просим финальный ответ без инструментов.
        log.warning(
            "agent_tool_iterations_exhausted",
            agent=definition.key,
            step=task.step_key,
            tool_calls=tool_calls_made,
        )
        messages.append(
            ChatMessage(
                role=Role.user,
                content=(
                    "Лимит обращений к инструментам исчерпан. "
                    "Сформируй итоговый ответ по уже собранным данным строго в требуемом JSON-формате."
                ),
            )
        )
        final = await self._gateway.complete(
            CompletionRequest(
                model=definition.binding.model_key,
                messages=messages,
                temperature=definition.binding.temperature,
                max_output_tokens=definition.binding.max_output_tokens,
            ),
            definition.binding,
            context=f"agent:{definition.key}:final",
            agent_key=definition.key,
        )
        return self._build_outcome(definition, task, final.content)

    def _build_messages(
        self,
        definition: AgentDefinition,
        task: AgentTask,
        business: BusinessContext,
        memory: RunMemory,
    ) -> list[ChatMessage]:
        """Собирает диалог. Системная часть — только из доверенных источников."""
        system_parts = [
            definition.system_prompt,
            UNTRUSTED_CONTRACT,
            business.render(),
            RESPONSE_CONTRACT,
        ]
        if definition.output_contract:
            system_parts.insert(
                1,
                f"ТРЕБОВАНИЯ К РЕЗУЛЬТАТУ:\n{json.dumps(definition.output_contract, ensure_ascii=False)}",
            )

        user_parts = [f"ЗАДАЧА ШАГА:\n{task.objective}"]
        dependencies = memory.render_dependencies(task.depends_on)
        if dependencies:
            user_parts.append(dependencies)
        if task.parameters:
            user_parts.append(
                "ПАРАМЕТРЫ ШАГА:\n" + json.dumps(task.parameters, ensure_ascii=False, indent=2)
            )

        return [
            ChatMessage(role=Role.system, content="\n\n".join(system_parts)),
            ChatMessage(role=Role.user, content="\n\n".join(user_parts)),
        ]

    async def _execute_tool(
        self, definition: AgentDefinition, task: AgentTask, call: ToolCall
    ) -> ChatMessage:
        """Вызывает инструмент с проверкой прав, лимитов и таймаута."""
        tool = self._tools.get(call.name)
        if tool is None:
            # Модель запросила инструмент, который агенту не подключён.
            log.warning("tool_not_allowed", agent=definition.key, tool=call.name)
            return self._tool_message(call, "Инструмент недоступен для этого агента.")

        used = self._tool_call_counts.get(call.name, 0)
        limit = self._tool_call_limits.get(call.name, 10)
        if used >= limit:
            return self._tool_message(call, f"Лимит вызовов инструмента исчерпан ({limit}).")
        self._tool_call_counts[call.name] = used + 1

        await self._publisher.emit(
            EventType.tool_started,
            {
                "call_id": call.id,
                "step_key": task.step_key,
                "agent_key": definition.key,
                "tool_key": call.name,
                "tool_name": tool.name,
                "display_input": tool.display_input(call.arguments),
            },
            step_key=task.step_key,
            agent_key=definition.key,
        )

        started = time.monotonic()
        timeout = float(tool.config.get("timeout_seconds", 60))
        result: ToolResult | None = None
        try:
            result = await asyncio.wait_for(
                tool.execute(call.arguments, self._tool_context), timeout=timeout
            )
        except TimeoutError:
            summary, status = "Инструмент не ответил вовремя", "timeout"
        except Exception as exc:  # noqa: BLE001 - сбой инструмента не роняет агента
            log.warning("tool_execution_failed", tool=call.name, error=str(exc))
            summary, status = "Ошибка выполнения инструмента", "failed"
        else:
            summary = result.summary
            status = "ok" if result.success else "failed"

        duration = round(time.monotonic() - started, 2)
        await self._publisher.emit(
            EventType.tool_finished,
            {
                "call_id": call.id,
                "step_key": task.step_key,
                "agent_key": definition.key,
                "tool_key": call.name,
                "status": status,
                "summary": summary,
                "sources": result.sources if result else [],
                "duration_seconds": duration,
            },
            step_key=task.step_key,
            agent_key=definition.key,
        )

        if result is None:
            return self._tool_message(call, summary)

        # Платный инструмент (веб-поиск) обращается к провайдеру сам — его
        # стоимость учитывается наравне с вызовами модели и списывается
        # с баланса компании.
        await self._gateway.record_tool_cost(
            tool_key=call.name, cost_rub=result.cost_rub, agent_key=definition.key
        )
        return self._tool_message(call, result.content[:MAX_TOOL_RESULT_CHARS])

    @staticmethod
    def _tool_message(call: ToolCall, content: str) -> ChatMessage:
        return ChatMessage(role=Role.tool, content=content, tool_call_id=call.id, name=call.name)

    def _build_outcome(self, definition: AgentDefinition, task: AgentTask, raw: str) -> StepOutcome:
        """Разбирает ответ агента и очищает его перед публикацией."""
        parsed = parse_json_response(raw)
        content, findings = scan_agent_output(str(parsed.get("content") or raw).strip())
        if findings:
            log.warning("agent_output_leak_blocked", agent=definition.key, rules=findings)
        if not content:
            # Пустой результат должен читаться как пустой: Alex обязан увидеть,
            # что материала нет, и не выдавать за вывод собственную догадку.
            log.warning("agent_returned_empty", agent=definition.key, step=task.step_key)
            content = "Агент не вернул содержательного результата."

        summary = str(parsed.get("summary") or "").strip()[:MAX_SUMMARY_CHARS]
        if not summary:
            summary = f"Агент «{definition.name}» завершил работу"

        highlights = [
            str(item)[:300] for item in (parsed.get("highlights") or []) if str(item).strip()
        ][:6]

        data = parsed.get("data")
        return StepOutcome(
            step_key=task.step_key,
            agent_key=definition.key,
            agent_name=definition.name,
            objective=task.objective,
            summary=summary,
            content=content,
            highlights=highlights,
            data=data if isinstance(data, dict) else {},
        )


def parse_json_response(raw: str) -> dict[str, Any]:
    """Разбирает JSON-ответ модели, переживая типовые отклонения формата.

    Модели периодически оборачивают JSON в ```json-блок или добавляют текст
    до/после. Разрушать из-за этого весь запуск нельзя.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text[3:]
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return {"content": raw}
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return {"content": raw}

    return parsed if isinstance(parsed, dict) else {"content": raw}


def render_external_block(content: str, source: str) -> str:
    """Оборачивает внешний контент как недоверенные данные (для реэкспорта)."""
    return wrap_untrusted(content, source=source)
