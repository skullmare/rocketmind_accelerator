"""DTO диалога, ходов и событий."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import APIModel


class SendMessageIn(BaseModel):
    content: str = Field(default="", max_length=20_000)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class AttachmentOut(BaseModel):
    file_id: str
    filename: str
    content_type: str
    size_bytes: str | None = None


class ArtifactOut(BaseModel):
    artifact_id: str
    kind: str
    title: str
    download_url: str | None = None
    size_bytes: int | None = None


class MessageOut(APIModel):
    id: uuid.UUID
    role: str
    content: str
    status: str
    position: int
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    #: Пайплайн хода: текст, вызовы инструментов и работа агентов по порядку.
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)
    run_id: uuid.UUID | None = None
    created_at: datetime


class SendMessageOut(BaseModel):
    """Ответ на отправку сообщения.

    `run_id` нужен клиенту немедленно: по нему открывается SSE-поток,
    в котором появится ответ Alex.
    """

    message: MessageOut
    run_id: uuid.UUID


class RunStepOut(APIModel):
    id: uuid.UUID
    step_key: str
    agent_key: str
    objective: str
    status: str
    summary: str | None = None
    wave: int = 0
    cost_usd: float = 0.0
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RunOut(APIModel):
    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    status: str
    plan: dict[str, Any] = Field(default_factory=dict)
    cost_usd: float = 0.0
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class RunDetailOut(BaseModel):
    run: RunOut
    steps: list[RunStepOut]


class RunEventOut(BaseModel):
    seq: int
    type: str
    run_id: str
    step_key: str | None = None
    agent_key: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: datetime


class ActiveRunOut(BaseModel):
    """Активный ход проекта (или его отсутствие)."""

    run_id: uuid.UUID | None = None
    status: str | None = None
