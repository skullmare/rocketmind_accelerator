"""DTO файлов и биллинга."""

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


class PlanLimitsOut(BaseModel):
    max_projects: int
    max_members: int
    max_runs_per_month: int
    max_cost_usd_per_month: float
    max_cost_usd_per_run: float
    max_storage_mb: int
    max_parallel_runs: int


class UsageOut(BaseModel):
    plan: str
    limits: PlanLimitsOut
    runs_this_month: int
    runs_left: int
    cost_this_month_usd: float
    budget_left_usd: float
    projects: int
    storage_mb: float


class UsageByAgentOut(BaseModel):
    agent_key: str
    cost_usd: float
    tokens: int
    calls: int
