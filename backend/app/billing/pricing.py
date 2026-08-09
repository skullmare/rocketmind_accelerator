"""Расчёт стоимости работы моделей.

Одна формула на всю систему: токены × цена за 1M токенов = стоимость в
рублях. Функции чистые — их легко проверить тестом и невозможно случайно
«уточнить» в одном месте из трёх.

Курса валют здесь нет и быть не должно: RouterAI публикует цены сразу
в рублях, в той же валюте, в которой ведётся баланс компании. Любой
промежуточный пересчёт добавил бы только потерю точности.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

#: Цены провайдера публикуются за миллион токенов.
TOKENS_PER_PRICE_UNIT = 1_000_000

#: Точность рублёвых сумм: списание за один вызов бывает долями копейки.
RUB_QUANTUM = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class TokenPrices:
    """Цены модели за 1M входных и выходных токенов в рублях."""

    input_per_1m: float
    output_per_1m: float

    def cost_rub(self, input_tokens: int, output_tokens: int) -> float:
        """Стоимость вызова по прайс-листу."""
        return (
            input_tokens * self.input_per_1m + output_tokens * self.output_per_1m
        ) / TOKENS_PER_PRICE_UNIT


def to_money(cost_rub: float) -> Decimal:
    """Переводит посчитанную стоимость в сумму, которая двигается по балансу.

    Возвращает `Decimal`: с этого момента величина становится деньгами,
    и складывать её во float уже нельзя.
    """
    if cost_rub <= 0:
        return Decimal("0")
    return quantize_rub(Decimal(str(cost_rub)))


def quantize_rub(amount: Decimal) -> Decimal:
    """Приводит рублёвую сумму к хранимой точности."""
    return amount.quantize(RUB_QUANTUM, rounding=ROUND_HALF_UP)
