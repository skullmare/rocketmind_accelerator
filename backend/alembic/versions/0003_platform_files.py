"""Файлы платформы: company_id может отсутствовать.

Документ глобальной базы знаний (`knowledge_bases.company_id IS NULL`)
принадлежит платформе, а не компании. Раньше колонка `files.company_id` была
обязательной, поэтому загрузка такого документа падала на внешнем ключе.

Revision ID: 0003_platform_files
Revises: 0002_message_timeline
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_platform_files"
down_revision: str | None = "0002_message_timeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "files",
        "company_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )


def downgrade() -> None:
    # Файлы платформы к компании не относятся: восстановить NOT NULL можно,
    # только убрав их — придумывать им владельца было бы враньём.
    op.execute(sa.text("DELETE FROM files WHERE company_id IS NULL"))
    op.alter_column(
        "files",
        "company_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
