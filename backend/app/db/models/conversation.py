"""Диалог внутри проекта.

Проект — это чат с Alex. Пользователь пишет сообщения, прикладывает файлы,
Alex отвечает и при необходимости делегирует работу специализированным агентам.

Ключевые сущности:
  * `Message` — реплика в диалоге (пользователя или Alex);
  * `Run` (см. `run.py`) — один «ход» Alex: обработка одного сообщения
    пользователя со всеми делегированиями, событиями и стоимостью;
  * `ConversationSummary` — свёрнутая история старых сообщений, чтобы диалог
    мог длиться месяцами, не упираясь в контекстное окно модели.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MessageRole:
    """Роли реплик. Строки, а не enum БД — проще расширять."""

    user = "user"
    assistant = "assistant"
    system = "system"


class MessageStatus:
    pending = "pending"
    streaming = "streaming"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class Message(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Реплика в чате проекта."""

    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_project_created", "project_id", "created_at"),
        Index("ix_messages_project_position", "project_id", "position"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Ход Alex, породивший это сообщение (для ответов ассистента).
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )

    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=MessageStatus.completed, nullable=False)
    # Монотонная позиция в диалоге: устойчива к одинаковым временным меткам.
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Прикреплённые файлы: [{"file_id": ..., "filename": ..., "content_type": ...}]
    attachments: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    # Текст, извлечённый из приложенных файлов. Хранится отдельно от `content`
    # намеренно: модели он нужен, а пользователю — нет. Тот, кто приложил файл,
    # видит вложение карточкой и не должен читать в своей же реплике
    # распечатку его содержимого. Заполняется один раз, перед первым ходом.
    attachments_text: Mapped[str | None] = mapped_column(Text)
    # Сгенерированные артефакты ответа: [{"file_id": ..., "kind": "pdf", "title": ...}]
    artifacts: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    # Пайплайн хода: чередование текста Alex, вызовов инструментов и работы
    # вызванных агентов (см. `app/ai/events/timeline.py`). Сохраняется по
    # завершении хода, чтобы историю можно было пересматривать целиком —
    # события в `run_events` для этого пришлось бы сворачивать при каждом показе.
    timeline: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    # Служебные пометки для UI (какие агенты работали, сколько стоил ход).
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    # Сообщение уже вошло в свёрнутую историю и не передаётся модели целиком.
    is_compacted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ConversationSummary(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Свёртка старой части диалога.

    Когда история перестаёт помещаться в контекст, ранние сообщения
    заменяются сжатым конспектом — так диалог остаётся бесконечным,
    а стоимость хода не растёт линейно с длиной чата.
    """

    __tablename__ = "conversation_summaries"

    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Позиция последнего сообщения, вошедшего в свёртку.
    covers_up_to_position: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Устойчивые факты о бизнесе, извлечённые из диалога (профиль проекта).
    facts: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
