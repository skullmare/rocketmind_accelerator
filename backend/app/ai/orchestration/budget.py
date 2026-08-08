"""Предохранители запуска: время, стоимость, объём работы.

Мультиагентная система без ограничителей склонна к двум патологиям:
бесконечный цикл «агент вызывает агента» и неконтролируемый расход бюджета.
`RunBudget` — единственный источник правды по лимитам конкретного запуска.
Снимок лимитов фиксируется при старте, чтобы изменение настроек на лету не
влияло на уже идущий запуск.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings


class BudgetExceeded(Exception):
    """Достигнут один из лимитов запуска."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(slots=True)
class RunBudget:
    """Лимиты и текущее потребление запуска."""

    max_steps: int
    max_parallel: int
    max_tool_iterations: int
    max_depth: int
    max_cost_usd: float
    timeout_seconds: int
    agent_timeout_seconds: int

    started_at: float = field(default_factory=time.monotonic)
    steps_executed: int = 0
    cost_usd: float = 0.0
    depth: int = 0

    @classmethod
    def from_settings(cls, settings: Settings, *, max_cost_usd: float | None = None) -> RunBudget:
        return cls(
            max_steps=settings.run_max_steps,
            max_parallel=settings.run_max_parallel,
            max_tool_iterations=settings.run_max_tool_iterations,
            max_depth=settings.run_max_depth,
            max_cost_usd=max_cost_usd or settings.run_max_cost_usd,
            timeout_seconds=settings.run_timeout_seconds,
            agent_timeout_seconds=settings.agent_timeout_seconds,
        )

    def snapshot(self) -> dict[str, Any]:
        """Сохраняемый в БД снимок лимитов запуска."""
        return {
            "max_steps": self.max_steps,
            "max_parallel": self.max_parallel,
            "max_tool_iterations": self.max_tool_iterations,
            "max_depth": self.max_depth,
            "max_cost_usd": self.max_cost_usd,
            "timeout_seconds": self.timeout_seconds,
        }

    @property
    def elapsed_seconds(self) -> float:
        return time.monotonic() - self.started_at

    @property
    def remaining_seconds(self) -> float:
        return max(self.timeout_seconds - self.elapsed_seconds, 0.0)

    @property
    def cost_used_percent(self) -> int:
        if self.max_cost_usd <= 0:
            return 0
        return int(min(self.cost_usd / self.max_cost_usd, 1.0) * 100)

    def check_time(self) -> None:
        if self.elapsed_seconds >= self.timeout_seconds:
            raise BudgetExceeded(
                "timeout",
                f"Запуск превысил лимит времени ({self.timeout_seconds} с)",
            )

    def check_cost(self) -> None:
        if self.cost_usd >= self.max_cost_usd:
            raise BudgetExceeded(
                "cost",
                f"Запуск исчерпал бюджет ({self.max_cost_usd:.2f} USD)",
            )

    def register_step(self) -> None:
        """Учитывает выполненный шаг и проверяет лимит их количества."""
        self.steps_executed += 1
        if self.steps_executed > self.max_steps:
            raise BudgetExceeded(
                "steps",
                f"Превышен лимит шагов запуска ({self.max_steps})",
            )

    def register_cost(self, amount_usd: float) -> None:
        self.cost_usd += amount_usd
        self.check_cost()

    def enter_depth(self) -> None:
        """Фиксирует вход на новый уровень вложенности вызовов агентов."""
        self.depth += 1
        if self.depth > self.max_depth:
            raise BudgetExceeded(
                "depth",
                f"Превышена допустимая глубина вызовов агентов ({self.max_depth})",
            )

    def exit_depth(self) -> None:
        self.depth = max(self.depth - 1, 0)

    def check_all(self) -> None:
        """Полная проверка перед каждым шагом."""
        self.check_time()
        self.check_cost()

    def should_warn(self) -> str | None:
        """Возвращает вид предупреждения, если запуск близок к лимиту."""
        if self.cost_used_percent >= 80:
            return "cost"
        if self.timeout_seconds and self.elapsed_seconds / self.timeout_seconds >= 0.8:
            return "time"
        return None
