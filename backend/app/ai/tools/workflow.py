"""Инструмент `run_workflow` — пакетный запуск группы агентов по графу.

Отличие от `delegate_to_agent`: там Alex поручает одну задачу и получает
результат обратно в диалог; здесь Alex один раз описывает целый граф работ
с зависимостями, и система прогоняет его волнами, параллеля независимые ветки.

Когда это выгоднее:
  * задача требует 4+ агентов со связями между собой;
  * промежуточные результаты не нужны Alex «на руки» — важен только итог.

Экономика: один вызов вместо N кругов «Alex → агент → Alex» экономит и время,
и деньги, потому что контекст Alex не перечитывается на каждом круге.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.ai.orchestration.plan import ExecutionPlan, PlanStep
from app.ai.tools.base import BaseTool, ToolContext, ToolResult
from app.core.errors import GuardrailViolation
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_WORKFLOW_STEPS = 12

#: Запускает валидированный план и возвращает сводку по шагам.
WorkflowRunner = Callable[[ExecutionPlan, ToolContext], Awaitable[str]]


class RunWorkflowTool(BaseTool):
    """Запуск группы агентов как графа задач."""

    implementation_key = "run_workflow"

    def __init__(
        self,
        *,
        available_agents: list[tuple[str, str, str]],
        runner: WorkflowRunner,
    ) -> None:
        super().__init__(
            name="run_workflow",
            description=(
                "Запусти сразу несколько агентов как связанный граф задач. Используй для "
                "крупных задач (бизнес-план, стратегия выхода на рынок, комплексный аудит), "
                "где нужно 4+ агентов и часть из них зависит от результатов других. "
                "Для одной-двух задач используй delegate_to_agent."
            ),
            config={},
        )
        self._available = {key for key, _, _ in available_agents}
        self._catalog = available_agents
        self._runner = runner

    @property
    def parameters_schema(self) -> dict[str, Any]:
        catalog = "\n".join(f"- {key}: {name}" for key, name, _ in self._catalog)
        return {
            "type": "object",
            "properties": {
                "strategy": {
                    "type": "string",
                    "maxLength": 1000,
                    "description": "Как ты декомпозировал задачу и почему такой порядок.",
                },
                "steps": {
                    "type": "array",
                    "maxItems": MAX_WORKFLOW_STEPS,
                    "description": f"Шаги графа. Доступные агенты:\n{catalog}",
                    "items": {
                        "type": "object",
                        "properties": {
                            "step_key": {
                                "type": "string",
                                "maxLength": 64,
                                "description": "Уникальный идентификатор шага: латиница, цифры, подчёркивание.",
                            },
                            "agent_key": {
                                "type": "string",
                                "enum": sorted(self._available),
                            },
                            "objective": {
                                "type": "string",
                                "maxLength": 1500,
                                "description": "Самодостаточная задача агенту со всем нужным контекстом.",
                            },
                            "depends_on": {
                                "type": "array",
                                "items": {"type": "string"},
                                "maxItems": 6,
                                "description": "Шаги, чьи результаты нужны этому шагу. Пусто = можно запускать сразу.",
                            },
                        },
                        "required": ["step_key", "agent_key", "objective"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["steps"],
            "additionalProperties": False,
        }

    def display_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        steps = arguments.get("steps")
        return {
            "steps": [
                {
                    "step_key": str(item.get("step_key", ""))[:64],
                    "agent_key": str(item.get("agent_key", ""))[:64],
                    "title": str(item.get("objective", ""))[:120],
                    "status": "pending",
                }
                for item in (steps if isinstance(steps, list) else [])[:MAX_WORKFLOW_STEPS]
                if isinstance(item, dict)
            ]
        }

    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        raw_steps = arguments.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            return ToolResult.failure("Не переданы шаги workflow")

        steps: list[PlanStep] = []
        for index, item in enumerate(raw_steps[:MAX_WORKFLOW_STEPS], start=1):
            if not isinstance(item, dict):
                continue
            try:
                steps.append(
                    PlanStep(
                        step_key=str(item.get("step_key") or f"step_{index}").strip().lower(),
                        agent_key=str(item.get("agent_key") or "").strip(),
                        objective=str(item.get("objective") or "").strip(),
                        depends_on=[
                            str(dependency).strip().lower()
                            for dependency in (item.get("depends_on") or [])
                            if str(dependency).strip()
                        ],
                    )
                )
            except ValueError as exc:
                log.warning("workflow_step_invalid", error=str(exc))

        if not steps:
            return ToolResult.failure("Все шаги workflow оказались некорректными")

        plan = ExecutionPlan(strategy=str(arguments.get("strategy") or "")[:1000], steps=steps)
        try:
            summary = await self._runner(plan, context)
        except GuardrailViolation as exc:
            # План не прошёл проверку — возвращаем причину модели, чтобы она
            # исправила граф, а не прерываем весь ход.
            return ToolResult.failure(f"План отклонён: {exc.message}")

        return ToolResult(content=summary, summary=f"Выполнено шагов: {len(steps)}")
