"""Стоимость AI-запросов в рамках одного запуска.

Цена модели — понятие биллинга, поэтому её тип берётся оттуда
(`app.billing.pricing.TokenPrices`): иметь два одинаковых прайс-объекта в
двух слоях означало бы рано или поздно посчитать стоимость по-разному.
Здесь остаётся только накопление потребления хода — оно нужно шлюзу, чтобы
следить за бюджетом.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ai.providers.base import Usage
from app.billing.pricing import TokenPrices

#: Цена модели за 1M входных и выходных токенов (рубли).
ModelPricing = TokenPrices


def cost_for_usage(usage: Usage, prices: TokenPrices) -> float:
    """Стоимость вызова по прайс-листу модели."""
    return prices.cost_rub(usage.input_tokens, usage.output_tokens)


@dataclass(slots=True)
class CostAccumulator:
    """Накопитель потребления в рамках одного запуска."""

    cost_rub: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, usage: Usage, prices: TokenPrices) -> float:
        """Учитывает вызов и возвращает его стоимость.

        Если провайдер сообщил фактическую стоимость, берётся она: расчёт по
        прайс-листу не знает про кэширование промпта и актуальные цены, из-за
        чего итог расходится со счётом провайдера.
        """
        delta = usage.cost_rub if usage.cost_rub is not None else cost_for_usage(usage, prices)
        self.cost_rub += delta
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        return delta

    def add_flat(self, amount_rub: float) -> None:
        """Учитывает фиксированную стоимость (вызов платного инструмента)."""
        self.cost_rub += amount_rub
