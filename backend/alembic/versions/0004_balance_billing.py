"""Баланс компании вместо тарифных планов.

Тарифы убраны: у компании есть рублёвый баланс, каждый вызов модели
списывается с него, а пополнение приходит платежом ЮKassa. Таблица
подписок больше не нужна.

Записи потребления дополняются ценами модели на момент вызова и стоимостью
в рублях: выставленный счёт не должен меняться при следующей синхронизации
прайса OpenRouter.

Revision ID: 0004_balance_billing
Revises: 0003_platform_files
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_balance_billing"
down_revision: str | None = "0003_platform_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(16, 4)


def upgrade() -> None:
    op.create_table(
        "company_balances",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("amount_rub", MONEY, nullable=False, server_default=sa.text("0")),
        sa.Column("total_topped_up_rub", MONEY, nullable=False, server_default=sa.text("0")),
        sa.Column("total_spent_rub", MONEY, nullable=False, server_default=sa.text("0")),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_company_balances_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_balances")),
    )
    op.create_index(
        op.f("ix_company_balances_company_id"), "company_balances", ["company_id"], unique=True
    )

    op.create_table(
        "payments",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.String(length=120), nullable=True),
        sa.Column("amount_rub", MONEY, nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("confirmation_url", sa.Text(), nullable=True),
        sa.Column("credited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "meta",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_payments_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_payments_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
    )
    op.create_index(op.f("ix_payments_company_id"), "payments", ["company_id"], unique=False)
    # Уникальность внешнего идентификатора делает зачисление идемпотентным:
    # повторное уведомление ЮKassa не может создать второй платёж.
    op.create_index(op.f("ix_payments_external_id"), "payments", ["external_id"], unique=True)

    # --- Записи потребления --------------------------------------------------
    op.add_column("usage_records", sa.Column("project_id", sa.UUID(), nullable=True))
    op.add_column(
        "usage_records",
        sa.Column(
            "input_price_per_1m", sa.Float(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "usage_records",
        sa.Column(
            "output_price_per_1m", sa.Float(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "usage_records",
        sa.Column("usd_rub_rate", sa.Float(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "usage_records",
        sa.Column("cost_rub", MONEY, nullable=False, server_default=sa.text("0")),
    )
    op.create_foreign_key(
        op.f("fk_usage_records_project_id_projects"),
        "usage_records",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_usage_records_project_id"), "usage_records", ["project_id"], unique=False
    )

    op.create_table(
        "balance_entries",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("amount_rub", MONEY, nullable=False),
        sa.Column("balance_after_rub", MONEY, nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("usage_record_id", sa.UUID(), nullable=True),
        sa.Column("payment_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_balance_entries_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["runs.id"],
            name=op.f("fk_balance_entries_run_id_runs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["usage_record_id"],
            ["usage_records.id"],
            name=op.f("fk_balance_entries_usage_record_id_usage_records"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name=op.f("fk_balance_entries_payment_id_payments"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_balance_entries")),
    )
    op.create_index(
        op.f("ix_balance_entries_company_id"), "balance_entries", ["company_id"], unique=False
    )
    op.create_index(
        op.f("ix_balance_entries_created_at"), "balance_entries", ["created_at"], unique=False
    )

    # Каждая существующая компания получает нулевой баланс: без строки
    # первое же списание создавало бы её в момент вызова модели.
    op.execute(
        sa.text(
            "INSERT INTO company_balances (id, company_id, amount_rub, "
            "total_topped_up_rub, total_spent_rub) "
            "SELECT gen_random_uuid(), id, 0, 0, 0 FROM companies"
        )
    )

    op.drop_index(op.f("ix_subscriptions_company_id"), table_name="subscriptions")
    op.drop_table("subscriptions")


def downgrade() -> None:
    op.create_table(
        "subscriptions",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("plan", sa.String(length=32), nullable=False, server_default="free"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column(
            "period_start",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "period_end",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now() + interval '30 days'"),
        ),
        sa.Column(
            "limits_override",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("external_customer_id", sa.String(length=120), nullable=True),
        sa.Column("external_subscription_id", sa.String(length=120), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_subscriptions_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscriptions")),
    )
    op.create_index(
        op.f("ix_subscriptions_company_id"), "subscriptions", ["company_id"], unique=True
    )

    op.drop_index(op.f("ix_balance_entries_created_at"), table_name="balance_entries")
    op.drop_index(op.f("ix_balance_entries_company_id"), table_name="balance_entries")
    op.drop_table("balance_entries")

    op.drop_index(op.f("ix_usage_records_project_id"), table_name="usage_records")
    op.drop_constraint(
        op.f("fk_usage_records_project_id_projects"), "usage_records", type_="foreignkey"
    )
    for column in ("cost_rub", "usd_rub_rate", "output_price_per_1m", "input_price_per_1m",
                   "project_id"):
        op.drop_column("usage_records", column)

    op.drop_index(op.f("ix_payments_external_id"), table_name="payments")
    op.drop_index(op.f("ix_payments_company_id"), table_name="payments")
    op.drop_table("payments")

    op.drop_index(op.f("ix_company_balances_company_id"), table_name="company_balances")
    op.drop_table("company_balances")
