"""Модель плана выполнения и его валидация.

План — это DAG: шаги с зависимостями, разбиваемые на «волны» параллельного
выполнения. План приходит от модели, поэтому он **недоверенный** и проходит
строгую проверку:

  * агент существует, активен и разрешён;
  * зависимости ссылаются только на существующие шаги;
  * циклов нет;
  * количество шагов не превышает лимит.

Невалидный план — это ошибка запуска, а не повод «как-нибудь выполнить».
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.core.errors import GuardrailViolation

MAX_OBJECTIVE_CHARS = 1500


class PlanStep(BaseModel):
    """Шаг плана: какой агент и с какой целью вызывается."""

    step_key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_\-]+$")
    agent_key: str = Field(min_length=1, max_length=64)
    objective: str = Field(min_length=1, max_length=MAX_OBJECTIVE_CHARS)
    depends_on: list[str] = Field(default_factory=list, max_length=12)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("depends_on")
    @classmethod
    def _unique_dependencies(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class ExecutionPlan(BaseModel):
    """План запуска целиком."""

    strategy: str = Field(default="", max_length=1000)
    steps: list[PlanStep] = Field(default_factory=list)

    def to_payload(self) -> dict[str, Any]:
        return self.model_dump()


@dataclass(slots=True)
class ValidatedPlan:
    """План, прошедший проверку, с рассчитанными волнами исполнения."""

    strategy: str
    steps: list[PlanStep]
    waves: list[list[PlanStep]] = field(default_factory=list)

    @property
    def step_count(self) -> int:
        return len(self.steps)

    def to_payload(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "steps": [
                {
                    "step_key": step.step_key,
                    "agent_key": step.agent_key,
                    "objective": step.objective,
                    "depends_on": step.depends_on,
                    "wave": wave_index,
                }
                for wave_index, wave in enumerate(self.waves)
                for step in wave
            ],
        }


class PlanValidator:
    """Проверяет план, полученный от модели."""

    def __init__(self, *, available_agent_keys: set[str], max_steps: int) -> None:
        self._available = available_agent_keys
        self._max_steps = max_steps

    def validate(self, plan: ExecutionPlan) -> ValidatedPlan:
        """Возвращает валидный план с волнами или бросает `GuardrailViolation`."""
        steps = plan.steps
        if not steps:
            raise GuardrailViolation("План пуст: не выбрано ни одного агента")
        if len(steps) > self._max_steps:
            raise GuardrailViolation(
                f"План превышает лимит шагов: {len(steps)} > {self._max_steps}"
            )

        self._assert_unique_keys(steps)
        self._assert_agents_available(steps)
        self._assert_dependencies_exist(steps)
        waves = self._build_waves(steps)

        return ValidatedPlan(strategy=plan.strategy, steps=steps, waves=waves)

    @staticmethod
    def _assert_unique_keys(steps: list[PlanStep]) -> None:
        keys = [step.step_key for step in steps]
        if len(keys) != len(set(keys)):
            raise GuardrailViolation("В плане есть шаги с одинаковыми идентификаторами")

    def _assert_agents_available(self, steps: list[PlanStep]) -> None:
        unknown = {step.agent_key for step in steps} - self._available
        if unknown:
            raise GuardrailViolation(
                "План ссылается на недоступных агентов",
                details={"agents": sorted(unknown)},
            )

    @staticmethod
    def _assert_dependencies_exist(steps: list[PlanStep]) -> None:
        keys = {step.step_key for step in steps}
        for step in steps:
            missing = set(step.depends_on) - keys
            if missing:
                raise GuardrailViolation(
                    f"Шаг «{step.step_key}» зависит от несуществующих шагов",
                    details={"missing": sorted(missing)},
                )
            if step.step_key in step.depends_on:
                raise GuardrailViolation(f"Шаг «{step.step_key}» зависит сам от себя")

    @staticmethod
    def _build_waves(steps: list[PlanStep]) -> list[list[PlanStep]]:
        """Топологическая сортировка по слоям (алгоритм Кана).

        Каждый слой — набор шагов, которые можно выполнять параллельно.
        Если слой оказался пустым при непустом остатке — в графе цикл.
        """
        by_key = {step.step_key: step for step in steps}
        pending = {step.step_key: set(step.depends_on) for step in steps}
        resolved: set[str] = set()
        waves: list[list[PlanStep]] = []

        while pending:
            ready = [key for key, deps in pending.items() if deps <= resolved]
            if not ready:
                raise GuardrailViolation(
                    "В плане обнаружена циклическая зависимость шагов",
                    details={"unresolved": sorted(pending)},
                )
            ready.sort()
            waves.append([by_key[key] for key in ready])
            resolved.update(ready)
            for key in ready:
                del pending[key]

        return waves
