"""Сборка контекста для агентов.

Контекст — то, что агент знает о ситуации: компания, пользователь, проект,
задача и результаты предыдущих шагов. Он собирается один раз на запуск и
передаётся всем агентам, чтобы они работали с одной картиной мира.

Пользовательские данные попадают в контекст **только** как недоверенные блоки.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.ai.agents.guardrails import wrap_untrusted


@dataclass(slots=True)
class BusinessContext:
    """Бизнес-контекст запуска: кто спрашивает и о чём."""

    company_id: UUID
    company_name: str
    company_industry: str | None
    company_description: str | None
    company_stage: str | None
    user_name: str | None
    user_role: str | None
    user_about: str | None
    project_id: UUID
    project_name: str
    project_description: str | None
    project_goal: str | None

    def render(self) -> str:
        """Формирует блок контекста для системного промпта агента."""
        facts = [
            f"Компания: {self.company_name}",
            f"Отрасль: {self.company_industry or 'не указана'}",
            f"Стадия: {self.company_stage or 'не указана'}",
            f"Проект: {self.project_name}",
            f"Цель проекта: {self.project_goal or 'не указана'}",
            f"Пользователь: {self.user_name or 'не указан'}",
            f"Роль пользователя в компании: {self.user_role or 'не указана'}",
        ]
        block = "\n".join(facts)

        details: list[str] = []
        if self.company_description:
            details.append(f"Описание компании: {self.company_description}")
        if self.project_description:
            details.append(f"Описание проекта: {self.project_description}")
        if self.user_about:
            details.append(f"О пользователе: {self.user_about}")

        rendered = f"КОНТЕКСТ ЗАДАЧИ:\n{block}"
        if details:
            rendered += "\n\n" + wrap_untrusted("\n".join(details), source="user_profile")
        return rendered


@dataclass(slots=True)
class StepOutcome:
    """Результат выполненного шага, доступный последующим шагам."""

    step_key: str
    agent_key: str
    agent_name: str
    objective: str
    summary: str
    content: str
    highlights: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    def render_for_prompt(self, *, full: bool = False) -> str:
        """Отдаёт результат шага в промпт следующего агента."""
        body = self.content if full else self.summary
        return (
            f"### Результат шага «{self.step_key}» (агент: {self.agent_name})\n"
            f"Задача шага: {self.objective}\n"
            f"{body}"
        )


class RunMemory:
    """Накопленные результаты шагов запуска.

    Простая структура вместо «векторной памяти»: в рамках одного запуска шагов
    десятки, а не тысячи, и передача точных зависимостей надёжнее и дешевле,
    чем семантический поиск по собственным промежуточным ответам.
    """

    def __init__(self) -> None:
        self._outcomes: dict[str, StepOutcome] = {}

    def add(self, outcome: StepOutcome) -> None:
        self._outcomes[outcome.step_key] = outcome

    def get(self, step_key: str) -> StepOutcome | None:
        return self._outcomes.get(step_key)

    def all(self) -> list[StepOutcome]:
        return list(self._outcomes.values())

    def render_dependencies(self, step_keys: list[str], *, full: bool = True) -> str:
        """Собирает блок с результатами шагов, от которых зависит текущий."""
        parts = [
            self._outcomes[key].render_for_prompt(full=full)
            for key in step_keys
            if key in self._outcomes
        ]
        if not parts:
            return ""
        return "РЕЗУЛЬТАТЫ ПРЕДЫДУЩИХ ШАГОВ:\n\n" + "\n\n".join(parts)

    def render_summaries(self) -> str:
        """Краткая сводка по всем шагам — для финальной синтезирующей фазы."""
        if not self._outcomes:
            return ""
        lines = [
            f"- [{outcome.step_key}] {outcome.agent_name}: {outcome.summary}"
            for outcome in self._outcomes.values()
        ]
        return "ВЫПОЛНЕННЫЕ ШАГИ:\n" + "\n".join(lines)
