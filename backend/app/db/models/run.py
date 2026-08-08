"""Запуски AI-workflow: сам запуск, шаги плана и поток событий."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import RunStatus, StepStatus


class Run(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Один «ход» Alex — обработка одного сообщения пользователя.

    Ход включает всё, что произошло между репликой пользователя и ответом
    Alex: рассуждение верхнего уровня, вызовы инструментов, делегирования
    специализированным агентам, события процесса и потраченный бюджет.
    """

    __tablename__ = "runs"
    __table_args__ = (Index("ix_runs_project_created", "project_id", "created_at"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Денормализовано намеренно: изоляция по компании проверяется в каждом запросе,
    # и лишний JOIN на горячем пути не нужен.
    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )

    # Сообщение пользователя, запустившее ход.
    # `use_alter` разрывает циклическую зависимость с `messages.run_id`:
    # внешний ключ создаётся отдельным ALTER после обеих таблиц.
    trigger_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL", use_alter=True),
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    user_input: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=RunStatus.queued, nullable=False, index=True
    )

    # Рабочий план хода (todo-лист), который Alex создаёт и обновляет по ходу
    # работы. Видим пользователю в реальном времени.
    plan: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # Итоговый результат для пользователя (markdown + структурированные секции).
    result: Mapped[dict | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)

    # Снимок бюджета на момент запуска — лимиты не должны меняться на лету.
    budget: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Монотонный счётчик событий: гарантирует порядок и позволяет докачать
    # пропущенное после переподключения SSE (Last-Event-ID).
    last_event_seq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    steps: Mapped[list[RunStep]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunStep.position"
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            RunStatus.completed,
            RunStatus.failed,
            RunStatus.cancelled,
            RunStatus.timed_out,
        }


class RunStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Делегирование = один вызов специализированного агента внутри хода.

    Создаётся как при пошаговом плане, так и при спонтанном делегировании
    из диалога: в обоих случаях это «Alex поручил задачу агенту».
    """

    __tablename__ = "run_steps"
    __table_args__ = (UniqueConstraint("run_id", "step_key", name="uq_run_steps_run_step_key"),)

    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL")
    )
    agent_key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Ключи шагов, результаты которых нужны этому шагу.
    depends_on: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    # Шаги одной волны выполняются параллельно.
    wave: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    objective: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=StepStatus.pending, nullable=False)
    output: Mapped[dict | None] = mapped_column(JSONB)
    # Короткое человекочитаемое резюме результата — безопасно для показа в UI.
    summary: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)

    attempt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    run: Mapped[Run] = relationship(back_populates="steps")


class RunEvent(UUIDPrimaryKeyMixin, Base):
    """Событие процесса выполнения — источник правды для SSE и аудита.

    События persist-ятся до отправки в Redis: это даёт replay при переподключении
    и полную историю запуска даже после рестарта воркера.
    """

    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_run_events_run_seq"),
        Index("ix_run_events_run_seq", "run_id", "seq"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    step_key: Mapped[str | None] = mapped_column(String(64))
    agent_key: Mapped[str | None] = mapped_column(String(64))
    # Полезная нагрузка уже прошла sanitize: внутренних рассуждений здесь нет.
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
