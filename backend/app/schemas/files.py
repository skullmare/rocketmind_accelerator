"""DTO файлов."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import APIModel


class FileOut(APIModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    project_id: uuid.UUID | None = None
    is_generated: bool
    scan_status: str
    created_at: datetime


class FileDownloadOut(BaseModel):
    url: str
    filename: str
    expires_in: int
