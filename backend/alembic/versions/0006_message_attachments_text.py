"""Текст вложений отдельно от текста реплики.

Содержимое приложенных файлов дописывалось прямо в `messages.content`.
Модели так удобно, но это же поле показывает интерфейс: пользователь видел
в своей реплике распечатку собственного документа. Текст переезжает в
отдельную колонку — интерфейс показывает реплику и карточки вложений,
а модель получает содержимое из памяти диалога.

Данные уже отправленных сообщений разделяются по маркеру, которым текст
приклеивался раньше.

Revision ID: 0006_message_attachments_text
Revises: 0005_balances_avatars
Create Date: 2026-08-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_message_attachments_text"
down_revision: str | None = "0005_balances_avatars"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Заголовок, которым содержимое файлов приклеивалось к реплике.
MARKER = "СОДЕРЖИМОЕ ПРИЛОЖЕННЫХ ФАЙЛОВ:"

#: Разделение старых сообщений. Затрагиваются только те, где склейку
#: выполнил сам сервис (`attachments_extracted`) — совпадение маркера
#: в обычном тексте пользователя ничего не меняет.
SPLIT_EXISTING = sa.text(
    """
    UPDATE messages
       SET attachments_text = btrim(
               substring(content from position(:marker in content) + char_length(:marker))
           ),
           content = btrim(left(content, position(:marker in content) - 1)),
           meta = meta - 'attachments_extracted'
     WHERE meta->>'attachments_extracted' = 'true'
       AND position(:marker in content) > 0
    """
)

#: Обратная склейка при откате: колонки не станет, текст должен уцелеть.
MERGE_BACK = sa.text(
    """
    UPDATE messages
       SET content = content || E'\\n\\n' || :marker || E'\\n' || attachments_text,
           meta = jsonb_set(meta, '{attachments_extracted}', 'true'::jsonb)
     WHERE attachments_text IS NOT NULL
       AND btrim(attachments_text) <> ''
    """
)


def upgrade() -> None:
    op.add_column("messages", sa.Column("attachments_text", sa.Text(), nullable=True))
    op.execute(SPLIT_EXISTING.bindparams(marker=MARKER))


def downgrade() -> None:
    op.execute(MERGE_BACK.bindparams(marker=MARKER))
    op.drop_column("messages", "attachments_text")
