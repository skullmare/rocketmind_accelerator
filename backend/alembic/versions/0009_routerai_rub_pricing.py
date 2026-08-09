"""Переход на RouterAI: цены и стоимость вызовов в рублях.

RouterAI публикует прайс сразу в рублях — в той же валюте, в которой ведётся
баланс компании. Поэтому промежуточная долларовая величина и курс перевода
из настроек больше не нужны: `usage_records.cost_rub` остаётся единственной
денежной величиной записи, а `cost_usd` и `usd_rub_rate` удаляются.

Уже накопленные записи не пересчитываются: `cost_rub` в них — это те рубли,
которые фактически были списаны с баланса, и менять историю списаний нельзя.
Долларовые колонки при этом теряются безвозвратно, поэтому `downgrade()`
возвращает их структуру, но не значения — восстановить их неоткуда.

Долларовые колонки, которые остаются нужны, переименованы в рублёвые, а их
значения переведены по курсу: `tools.cost_per_call_usd`, `runs.cost_usd` и
`run_steps.cost_usd`. Без пересчёта цена вызова инструмента и потраченное
на запуск занизились бы в сто раз, а предохранитель бюджета перестал бы
срабатывать. По тому же курсу переведены цены за 1M токенов в `ai_models`
и `usage_records`, а провайдер в `ai_models` переименован с `openrouter`
на `routerai`.

Revision ID: 0009_routerai_rub_pricing
Revises: 0008_roles_permissions
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_routerai_rub_pricing"
down_revision: str | None = "0008_roles_permissions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Курс, по которому RouterAI пересчитывает долларовый прайс вендоров
#: в рубли. Нужен разово — чтобы уже заведённые долларовые цены не оказались
#: рублёвыми после смены валюты.
USD_RUB_RATE = 100.0

#: Колонки со стоимостью, которые меняют только валюту: таблица, старое имя,
#: новое имя. Значения переводятся по курсу.
RENAMED_COST_COLUMNS = (
    ("tools", "cost_per_call_usd", "cost_per_call_rub"),
    ("runs", "cost_usd", "cost_rub"),
    ("run_steps", "cost_usd", "cost_rub"),
)

#: Пересчёт цен за 1M токенов. Идентификаторы — литералы: подставлять их
#: в текст запроса из переменных незачем, таблиц всего две.
PRICES_TO_RUB = (
    "UPDATE ai_models SET input_price_per_1m = input_price_per_1m * :rate, "
    "output_price_per_1m = output_price_per_1m * :rate",
    "UPDATE usage_records SET input_price_per_1m = input_price_per_1m * :rate, "
    "output_price_per_1m = output_price_per_1m * :rate",
)
PRICES_TO_USD = (
    "UPDATE ai_models SET input_price_per_1m = input_price_per_1m / :rate, "
    "output_price_per_1m = output_price_per_1m / :rate",
    "UPDATE usage_records SET input_price_per_1m = input_price_per_1m / :rate, "
    "output_price_per_1m = output_price_per_1m / :rate",
)

COST_TO_RUB = "UPDATE {table} SET {column} = {column} * :rate"
COST_TO_USD = "UPDATE {table} SET {column} = {column} / :rate"


def _rescale(statement: str) -> None:
    """Выполняет пересчёт с курсом, переданным параметром запроса."""
    op.execute(sa.text(statement).bindparams(rate=USD_RUB_RATE))


def upgrade() -> None:
    op.drop_column("usage_records", "cost_usd")
    op.drop_column("usage_records", "usd_rub_rate")

    for table, old_name, new_name in RENAMED_COST_COLUMNS:
        op.alter_column(table, old_name, new_column_name=new_name)
        _rescale(COST_TO_RUB.format(table=table, column=new_name))

    # Цены новых моделей приедут из каталога RouterAI при первом открытии
    # `/admin/models`; здесь переводятся уже заведённые.
    for statement in PRICES_TO_RUB:
        _rescale(statement)
    op.execute(sa.text("UPDATE ai_models SET provider = 'routerai' WHERE provider = 'openrouter'"))


def downgrade() -> None:
    op.execute(sa.text("UPDATE ai_models SET provider = 'openrouter' WHERE provider = 'routerai'"))
    for statement in PRICES_TO_USD:
        _rescale(statement)

    for table, old_name, new_name in RENAMED_COST_COLUMNS:
        _rescale(COST_TO_USD.format(table=table, column=new_name))
        op.alter_column(table, new_name, new_column_name=old_name)

    # Долларовая стоимость вызовов восстановлению не подлежит: она была
    # производной величиной и после удаления колонки нигде не хранится.
    op.add_column(
        "usage_records",
        sa.Column("usd_rub_rate", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "usage_records",
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
    )
