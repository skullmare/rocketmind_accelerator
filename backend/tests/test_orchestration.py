"""Тесты планирования и предохранителей запуска."""

from __future__ import annotations

import pytest

from app.ai.orchestration.budget import BudgetExceeded, RunBudget
from app.ai.orchestration.plan import ExecutionPlan, PlanStep, PlanValidator
from app.core.errors import GuardrailViolation

AVAILABLE = {"market_analyst", "competitor_analyst", "financial_modeler", "report_composer"}


def make_validator(max_steps: int = 10) -> PlanValidator:
    return PlanValidator(available_agent_keys=AVAILABLE, max_steps=max_steps)


def step(key: str, agent: str, depends: list[str] | None = None) -> PlanStep:
    return PlanStep(
        step_key=key, agent_key=agent, objective="Задача шага", depends_on=depends or []
    )


def test_independent_steps_run_in_one_wave() -> None:
    """Шаги без зависимостей попадают в одну волну и выполнятся параллельно."""
    plan = ExecutionPlan(
        steps=[step("market", "market_analyst"), step("rivals", "competitor_analyst")]
    )
    validated = make_validator().validate(plan)

    assert len(validated.waves) == 1
    assert len(validated.waves[0]) == 2


def test_dependencies_create_ordered_waves() -> None:
    """Зависимые шаги распределяются по волнам в правильном порядке."""
    plan = ExecutionPlan(
        steps=[
            step("market", "market_analyst"),
            step("rivals", "competitor_analyst"),
            step("finance", "financial_modeler", ["market"]),
            step("report", "report_composer", ["finance", "rivals"]),
        ]
    )
    validated = make_validator().validate(plan)

    assert len(validated.waves) == 3
    assert {s.step_key for s in validated.waves[0]} == {"market", "rivals"}
    assert [s.step_key for s in validated.waves[1]] == ["finance"]
    assert [s.step_key for s in validated.waves[2]] == ["report"]


def test_cycle_is_rejected() -> None:
    """Циклический план отклоняется — иначе исполнитель зациклится."""
    plan = ExecutionPlan(
        steps=[
            step("a", "market_analyst", ["b"]),
            step("b", "competitor_analyst", ["a"]),
        ]
    )
    with pytest.raises(GuardrailViolation, match="цикл"):
        make_validator().validate(plan)


def test_unknown_agent_is_rejected() -> None:
    """Выдуманный моделью агент не проходит валидацию."""
    plan = ExecutionPlan(steps=[step("a", "hacker_agent")])
    with pytest.raises(GuardrailViolation) as error:
        make_validator().validate(plan)
    assert "hacker_agent" in str(error.value.details)


def test_missing_dependency_is_rejected() -> None:
    plan = ExecutionPlan(steps=[step("a", "market_analyst", ["nonexistent"])])
    with pytest.raises(GuardrailViolation, match="несуществующих"):
        make_validator().validate(plan)


def test_step_limit_is_enforced() -> None:
    """План длиннее лимита отклоняется целиком."""
    plan = ExecutionPlan(steps=[step(f"s{i}", "market_analyst") for i in range(6)])
    with pytest.raises(GuardrailViolation, match="лимит шагов"):
        make_validator(max_steps=5).validate(plan)


def test_duplicate_step_keys_rejected() -> None:
    plan = ExecutionPlan(steps=[step("same", "market_analyst"), step("same", "competitor_analyst")])
    with pytest.raises(GuardrailViolation, match="одинаковыми"):
        make_validator().validate(plan)


def test_empty_plan_rejected() -> None:
    with pytest.raises(GuardrailViolation, match="пуст"):
        make_validator().validate(ExecutionPlan(steps=[]))


# --- Бюджет -----------------------------------------------------------------


def make_budget(**overrides: object) -> RunBudget:
    defaults = {
        "max_steps": 3,
        "max_parallel": 2,
        "max_tool_iterations": 4,
        "max_depth": 2,
        "max_cost_rub": 1.0,
        "timeout_seconds": 60,
        "agent_timeout_seconds": 30,
    }
    defaults.update(overrides)
    return RunBudget(**defaults)  # type: ignore[arg-type]


def test_step_limit_stops_run() -> None:
    """Превышение числа шагов прерывает запуск."""
    budget = make_budget()
    for _ in range(3):
        budget.register_step()
    with pytest.raises(BudgetExceeded) as error:
        budget.register_step()
    assert error.value.kind == "steps"


def test_cost_limit_stops_run() -> None:
    """Исчерпание бюджета прерывает запуск."""
    budget = make_budget(max_cost_rub=0.5)
    budget.register_cost(0.2)
    with pytest.raises(BudgetExceeded) as error:
        budget.register_cost(0.4)
    assert error.value.kind == "cost"


def test_depth_limit_prevents_infinite_nesting() -> None:
    """Глубина вложенных вызовов агентов ограничена."""
    budget = make_budget(max_depth=2)
    budget.enter_depth()
    budget.enter_depth()
    with pytest.raises(BudgetExceeded) as error:
        budget.enter_depth()
    assert error.value.kind == "depth"


def test_warning_fires_before_limit() -> None:
    """Пользователь предупреждается заранее, а не по факту остановки."""
    budget = make_budget(max_cost_rub=1.0)
    budget.cost_rub = 0.85
    assert budget.should_warn() == "cost"
    assert budget.cost_used_percent == 85


def test_snapshot_freezes_limits() -> None:
    """Снимок бюджета фиксирует лимиты на момент старта."""
    snapshot = make_budget().snapshot()
    assert snapshot["max_steps"] == 3
    assert snapshot["max_cost_rub"] == 1.0
