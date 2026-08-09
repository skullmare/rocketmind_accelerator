"""Подсчёт стоимости AI-запросов.

Цены берутся из таблицы `ai_models` (за 1M токенов) — так стоимость считается
локально, без обращения к биллингу провайдера, и её можно проверить в тестах.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ai.providers.base import Usage

TOKENS_PER_UNIT = 1_000_000


@dataclass(frozen=True, slots=True)
class ModelPricing:
    """Цена модели за 1M входных и выходных токенов (USD)."""

    input_per_1m: float
    output_per_1m: float

    def cost_for(self, usage: Usage) -> float:
        return (
            usage.input_tokens * self.input_per_1m + usage.output_tokens * self.output_per_1m
        ) / TOKENS_PER_UNIT


@dataclass(slots=True)
class CostAccumulator:
    """Накопитель потребления в рамках одного запуска."""

    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, usage: Usage, pricing: ModelPricing) -> float:
        """Учитывает вызов и возвращает его стоимость.

        Если провайдер сообщил фактическую стоимость, берётся она: расчёт по
        прайс-листу не знает про кэширование промпта и актуальные цены, из-за
        чего итог расходится со счётом провайдера.
        """
        delta = usage.cost_usd if usage.cost_usd is not None else pricing.cost_for(usage)
        self.cost_usd += delta
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        return delta

    def add_flat(self, amount_usd: float) -> None:
        """Учитывает фиксированную стоимость (вызов платного инструмента)."""
        self.cost_usd += amount_usd
