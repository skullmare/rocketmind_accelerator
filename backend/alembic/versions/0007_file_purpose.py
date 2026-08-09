"""Назначение файла в хранилище.

Хранилище общее: в нём лежат документы баз знаний, вложения переписки,
аватарки агентов и результаты работы агентов. По содержимому их не
различить, поэтому аватарка агента оказывалась в списке файлов, которые
предлагается подключить к базе знаний. Назначение фиксируется при загрузке
и дальше решает, что с файлом можно делать.

Существующие файлы размечаются по тому, где на них ссылаются: документы
баз знаний, аватарки агентов, сгенерированные артефакты; остальное —
вложения переписки (значение по умолчанию).

Revision ID: 0007_file_purpose
Revises: 0006_message_attachments_text
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_file_purpose"
down_revision: str | None = "0006_message_attachments_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_PURPOSE = "chat_attachment"

#: Разметка уже загруженных файлов. Порядок важен: назначение документа
#: базы знаний важнее прочих ролей файла, поэтому оно проставляется последним.
BACKFILL = (
    sa.text("UPDATE files SET purpose = 'generated' WHERE is_generated IS TRUE"),
    sa.text(
        """
        UPDATE files SET purpose = 'agent_avatar'
         WHERE id IN (
               SELECT avatar_file_id FROM agents WHERE avatar_file_id IS NOT NULL
                UNION
               SELECT avatar_thinking_file_id FROM agents
                WHERE avatar_thinking_file_id IS NOT NULL
         )
        """
    ),
    sa.text(
        """
        UPDATE files SET purpose = 'knowledge_document'
         WHERE id IN (SELECT file_id FROM documents WHERE file_id IS NOT NULL)
        """
    ),
)


def upgrade() -> None:
    op.add_column(
        "files",
        sa.Column(
            "purpose",
            sa.String(length=32),
            nullable=False,
            server_default=DEFAULT_PURPOSE,
        ),
    )
    op.create_index(op.f("ix_files_purpose"), "files", ["purpose"], unique=False)
    for statement in BACKFILL:
        op.execute(statement)


def downgrade() -> None:
    op.drop_index(op.f("ix_files_purpose"), table_name="files")
    op.drop_column("files", "purpose")
