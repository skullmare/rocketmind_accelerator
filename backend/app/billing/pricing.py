"""Расчёт стоимости работы моделей.

Одна формула на всю систему: токены × цена за 1M токенов = стоимость в USD,
затем перевод в рубли по курсу из настроек. Функции чистые — их легко
проверить тестом и невозможно случайно «уточнить» в одном месте из трёх.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

#: Цены провайдеров публикуются за миллион токенов.
TOKENS_PER_PRICE_UNIT = 1_000_000

#: Точность рублёвых сумм: списание за один вызов бывает долями копейки.
RUB_QUANTUM = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class TokenPrices:
    """Цены модели за 1M входных и выходных токенов в USD."""

    input_per_1m: float
    output_per_1m: float

    def cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        """Стоимость вызова по прайс-листу."""
        return (
            input_tokens * self.input_per_1m + output_tokens * self.output_per_1m
        ) / TOKENS_PER_PRICE_UNIT


def usd_to_rub(cost_usd: float, rate: float) -> Decimal:
    """Переводит стоимость в рубли по заданному курсу.

    Возвращает `Decimal`: с этого момента величина становится суммой, которая
    двигается по балансу, и складывать её во float уже нельзя.
    """
    if cost_usd <= 0 or rate <= 0:
        return Decimal("0")
    return quantize_rub(Decimal(str(cost_usd)) * Decimal(str(rate)))


def quantize_rub(amount: Decimal) -> Decimal:
    """Приводит рублёвую сумму к хранимой точности."""
    return amount.quantize(RUB_QUANTUM, rounding=ROUND_HALF_UP)


def rub_to_usd(amount_rub: Decimal, rate: float) -> float:
    """Обратный перевод — нужен, чтобы выразить остаток баланса в бюджете хода.

    Бюджет запуска и цены моделей живут в долларах, а баланс — в рублях;
    перевод здесь единственный и явный.
    """
    if rate <= 0:
        return 0.0
    return float(amount_rub) / rate
