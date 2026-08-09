"""Личный баланс пользователя и аватарки агентов.

Компанию теперь можно удалить, а её остаток не должен сгорать — он
переходит на личный баланс владельца, откуда переводится в другую
компанию. Отсюда две новые таблицы: сам баланс и неизменяемый журнал
движений по нему.

Агенты получают ссылки на загруженные файлы аватарок: анфас и «думающая».
Сами адреса уже хранились в `agents`, но указывали на внешние сайты —
теперь картинка лежит в хранилище платформы.

Revision ID: 0005_balances_avatars
Revises: 0004_balance_billing
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_balances_avatars"
down_revision: str | None = "0004_balance_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(16, 4)


def upgrade() -> None:
    op.create_table(
        "user_balances",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("amount_rub", MONEY, nullable=False, server_default=sa.text("0")),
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
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_balances_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_balances")),
    )
    op.create_index(op.f("ix_user_balances_user_id"), "user_balances", ["user_id"], unique=True)

    op.create_table(
        "user_balance_entries",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("amount_rub", MONEY, nullable=False),
        sa.Column("balance_after_rub", MONEY, nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_balance_entries_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_balance_entries")),
    )
    op.create_index(
        op.f("ix_user_balance_entries_user_id"), "user_balance_entries", ["user_id"], unique=False
    )
    op.create_index(
        op.f("ix_user_balance_entries_created_at"),
        "user_balance_entries",
        ["created_at"],
        unique=False,
    )

    # --- Аватарки агентов ----------------------------------------------------
    op.add_column("agents", sa.Column("avatar_file_id", sa.UUID(), nullable=True))
    op.add_column("agents", sa.Column("avatar_thinking_file_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_agents_avatar_file_id_files"),
        "agents",
        "files",
        ["avatar_file_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_agents_avatar_thinking_file_id_files"),
        "agents",
        "files",
        ["avatar_thinking_file_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_agents_avatar_thinking_file_id_files"), "agents", type_="foreignkey"
    )
    op.drop_constraint(op.f("fk_agents_avatar_file_id_files"), "agents", type_="foreignkey")
    op.drop_column("agents", "avatar_thinking_file_id")
    op.drop_column("agents", "avatar_file_id")

    op.drop_index(op.f("ix_user_balance_entries_created_at"), table_name="user_balance_entries")
    op.drop_index(op.f("ix_user_balance_entries_user_id"), table_name="user_balance_entries")
    op.drop_table("user_balance_entries")

    op.drop_index(op.f("ix_user_balances_user_id"), table_name="user_balances")
    op.drop_table("user_balances")
