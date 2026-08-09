"""DTO компаний, участников и проектов."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.db.models.enums import CompanyRole
from app.schemas.auth import UserOut
from app.schemas.common import APIModel


class CompanyCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    industry: str | None = Field(default=None, max_length=120)
    website: str | None = Field(default=None, max_length=512)
    size: str | None = Field(default=None, max_length=64)
    stage: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=5000)
    #: Должность пользователя, создающего компанию.
    my_position: str | None = Field(default=None, max_length=200)


class CompanyUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    industry: str | None = Field(default=None, max_length=120)
    website: str | None = Field(default=None, max_length=512)
    size: str | None = Field(default=None, max_length=64)
    stage: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=5000)


class CompanyOut(APIModel):
    id: uuid.UUID
    name: str
    slug: str
    industry: str | None = None
    website: str | None = None
    size: str | None = None
    stage: str | None = None
    description: str | None = None
    created_at: datetime


class CompanyWithRoleOut(BaseModel):
    company: CompanyOut
    role: CompanyRole
    #: Владелец компании — только он может её удалить.
    is_owner: bool = False


class CompanyDeletedOut(BaseModel):
    """Итог удаления компании: сколько денег ушло владельцу."""

    transferred_rub: float
    message: str


class MemberOut(BaseModel):
    id: uuid.UUID
    role: CompanyRole
    position: str | None = None
    user: UserOut


class MemberInviteIn(BaseModel):
    email: EmailStr
    role: CompanyRole = CompanyRole.member
    position: str | None = Field(default=None, max_length=200)


class MemberRoleUpdateIn(BaseModel):
    role: CompanyRole


class ProjectCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    goal: str | None = Field(default=None, max_length=5000)
    #: Первое сообщение Alex — можно создать проект и сразу поставить задачу.
    first_message: str | None = Field(default=None, max_length=20_000)


class ProjectUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    goal: str | None = Field(default=None, max_length=5000)


class ProjectOut(APIModel):
    id: uuid.UUID
    company_id: uuid.UUID
    name: str
    description: str | None = None
    goal: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class ProjectCreatedOut(ProjectOut):
    """Созданный проект и судьба его первого сообщения.

    Проект создаётся даже тогда, когда на балансе нет денег: иначе новый
    пользователь не смог бы завершить онбординг. Ход при этом не стартует,
    и интерфейс должен сказать об этом прямо, а не молча показать пустой чат.
    """

    #: Ход, запущенный первым сообщением. `None` — сообщение не отправлено.
    run_id: uuid.UUID | None = None
    #: Почему первое сообщение не ушло (нулевой баланс, лимит запусков).
    first_message_error: str | None = None


class ProjectSummaryOut(BaseModel):
    project: ProjectOut
    message_count: int
    last_activity: datetime


class ProjectStatsOut(BaseModel):
    """Сводные показатели проекта."""

    messages: int
    runs: int
    cost_rub: float
