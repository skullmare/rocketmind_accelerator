"""Пайплайн хода в сообщении ассистента.

Ответ Alex перестаёт быть «просто текстом»: вместе с ним сохраняется дерево
того, что происходило внутри хода — фрагменты текста, вызовы инструментов и
работа вызванных агентов. Это позволяет пересматривать пайплайн после
завершения хода, не сворачивая заново поток событий.

Revision ID: 0002_message_timeline
Revises: 0001_initial
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_message_timeline"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "timeline",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("messages", "timeline")
