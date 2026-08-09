"""DTO административной панели: агенты, инструменты, модели, знания, доступ."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models.enums import AgentCategory
from app.schemas.billing import PersonalBalanceEntryOut
from app.schemas.common import APIModel

# --- Модели -----------------------------------------------------------------


class AIModelImportIn(BaseModel):
    """Подключение модели из каталога OpenRouter.

    Ничего, кроме идентификатора, вводить не нужно: название, цены, размер
    контекста и поддержку инструментов система читает из каталога провайдера.
    Так прайс в системе всегда совпадает с прайсом, по которому выставляется
    счёт, а администратор не может ошибиться на порядок в цене.
    """

    model_key: str = Field(min_length=1, max_length=200)


class CatalogModelOut(BaseModel):
    """Модель каталога OpenRouter, пригодная для агентов."""

    model_key: str
    display_name: str
    description: str
    input_price_per_1m: float
    output_price_per_1m: float
    context_window: int
    max_output_tokens: int
    supports_tools: bool
    supports_json_mode: bool
    #: Уже подключена к платформе и доступна для назначения агентам.
    is_connected: bool = False


class SyncResultOut(BaseModel):
    """Итог синхронизации каталога."""

    updated: int
    message: str


class AIModelUpdateIn(BaseModel):
    """Частичное обновление подключённой модели.

    Через каталог приходят название и цены, а здесь администратор меняет то,
    что относится к использованию модели на платформе: активность и признак
    модели по умолчанию.
    """

    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = None
    input_price_per_1m: float | None = Field(default=None, ge=0)
    output_price_per_1m: float | None = Field(default=None, ge=0)
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    supports_tools: bool | None = None
    supports_json_mode: bool | None = None
    is_active: bool | None = None
    is_default: bool | None = None


class AIModelOut(APIModel):
    id: uuid.UUID
    provider: str
    model_key: str
    display_name: str
    description: str | None = None
    input_price_per_1m: float
    output_price_per_1m: float
    context_window: int
    max_output_tokens: int
    supports_tools: bool
    is_active: bool
    is_default: bool


# --- Инструменты ------------------------------------------------------------


class ToolIn(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    implementation: str = Field(min_length=1, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    timeout_seconds: int = Field(default=60, ge=1, le=600)
    max_calls_per_run: int = Field(default=10, ge=1, le=100)
    cost_per_call_usd: float = Field(default=0.0, ge=0)


class ToolUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    config: dict[str, Any] | None = None
    is_active: bool | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    max_calls_per_run: int | None = Field(default=None, ge=1, le=100)
    cost_per_call_usd: float | None = Field(default=None, ge=0)


class ToolOut(APIModel):
    id: uuid.UUID
    key: str
    name: str
    description: str
    implementation: str
    config: dict[str, Any]
    is_active: bool
    timeout_seconds: int
    max_calls_per_run: int
    cost_per_call_usd: float


# --- Агенты -----------------------------------------------------------------


class AgentIn(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    category: AgentCategory = AgentCategory.strategy
    system_prompt: str = Field(min_length=10, max_length=40_000)
    capabilities: list[str] = Field(default_factory=list, max_length=20)
    output_contract: dict[str, Any] = Field(default_factory=dict)
    # Аватарок здесь нет: их загружают отдельным маршрутом
    # `POST /admin/agents/{id}/avatar/{variant}`, а не строкой с адресом.
    accent_color: str | None = Field(default=None, max_length=16)
    model_id: uuid.UUID | None = None
    temperature: float = Field(default=0.4, ge=0, le=2)
    max_output_tokens: int = Field(default=4096, gt=0, le=64_000)
    max_tool_iterations: int = Field(default=4, ge=1, le=12)
    timeout_seconds: int = Field(default=300, ge=30, le=1800)
    is_active: bool = True
    access: dict[str, Any] = Field(default_factory=dict)
    behavior: dict[str, Any] = Field(default_factory=dict)
    sort_order: int = 100


class AgentUpdateIn(BaseModel):
    """Обновление агента. Ключ агента менять нельзя: на него ссылаются планы и история."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    category: AgentCategory | None = None
    system_prompt: str | None = Field(default=None, max_length=40_000)
    capabilities: list[str] | None = Field(default=None, max_length=20)
    output_contract: dict[str, Any] | None = None
    accent_color: str | None = Field(default=None, max_length=16)
    model_id: uuid.UUID | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int | None = Field(default=None, gt=0, le=64_000)
    max_tool_iterations: int | None = Field(default=None, ge=1, le=12)
    timeout_seconds: int | None = Field(default=None, ge=30, le=1800)
    is_active: bool | None = None
    access: dict[str, Any] | None = None
    behavior: dict[str, Any] | None = None
    sort_order: int | None = None

    @field_validator("model_id", mode="before")
    @classmethod
    def _empty_model_is_default(cls, value: object) -> object:
        """Пустая строка из формы означает «использовать модель по умолчанию».

        Без этого выбор пункта «По умолчанию» отправлял `""`, что не
        разбирается как UUID и возвращало 422 — модель нельзя было сменить.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value


class AgentOut(APIModel):
    id: uuid.UUID
    key: str
    name: str
    description: str
    category: str
    system_prompt: str
    capabilities: list[Any]
    output_contract: dict[str, Any]
    avatar_url: str | None = None
    avatar_thinking_url: str | None = None
    accent_color: str | None = None
    model_id: uuid.UUID | None = None
    temperature: float
    max_output_tokens: int
    max_tool_iterations: int
    timeout_seconds: int
    is_system: bool
    is_active: bool
    access: dict[str, Any]
    behavior: dict[str, Any]
    sort_order: int
    updated_at: datetime
    # Подключённые сущности: без них интерфейс не может показать текущее
    # состояние переключателей инструментов и баз знаний.
    tool_ids: list[uuid.UUID] = Field(default_factory=list)
    knowledge_base_ids: list[uuid.UUID] = Field(default_factory=list)


class AgentPublicOut(APIModel):
    """Витрина агента для пользователей: без системного промпта."""

    key: str
    name: str
    description: str
    category: str
    capabilities: list[Any]
    avatar_url: str | None = None
    avatar_thinking_url: str | None = None
    accent_color: str | None = None
    is_active: bool


class AgentToolsIn(BaseModel):
    tool_ids: list[uuid.UUID] = Field(default_factory=list, max_length=30)


class AgentKnowledgeIn(BaseModel):
    knowledge_base_ids: list[uuid.UUID] = Field(default_factory=list, max_length=30)


# --- Знания -----------------------------------------------------------------


class KnowledgeBaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    #: Необязателен: если не задан, генерируется из названия.
    slug: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    #: Пусто = глобальная база знаний платформы.
    company_id: uuid.UUID | None = None
    chunk_size: int = Field(default=1000, ge=200, le=4000)
    chunk_overlap: int = Field(default=150, ge=0, le=1000)
    is_active: bool = True


class KnowledgeBaseOut(APIModel):
    id: uuid.UUID
    company_id: uuid.UUID | None = None
    slug: str
    name: str
    description: str | None = None
    embedding_model: str
    chunk_size: int
    chunk_overlap: int
    is_active: bool
    document_count: int
    created_at: datetime


class DocumentFromFileIn(BaseModel):
    """Подключение к базе знаний уже загруженного файла."""

    file_id: uuid.UUID
    title: str | None = Field(default=None, max_length=500)


class StoredFileOut(BaseModel):
    """Файл из хранилища, доступный для переиспользования."""

    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    #: Уже подключён к этой базе знаний.
    is_attached: bool = False


class DocumentOut(APIModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    title: str
    source_type: str
    status: str
    error_message: str | None = None
    chunk_count: int
    token_count: int
    created_at: datetime


# --- Роли и права -----------------------------------------------------------


class PermissionOut(BaseModel):
    """Право доступа вместе с подписью для интерфейса.

    Список приходит с сервера, а не дублируется во фронтенде: подписи и
    набор прав должны совпадать с тем, что реально проверяется на API.
    """

    key: str
    label: str
    description: str


class RoleIn(BaseModel):
    """Новая роль. Идентификатор строится из названия — его не вводят."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    permissions: list[str] = Field(default_factory=list, max_length=50)


class RoleUpdateIn(BaseModel):
    """Изменение роли. Ключ неизменяем: на него могут ссылаться настройки."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    permissions: list[str] | None = Field(default=None, max_length=50)


class RoleOut(APIModel):
    id: uuid.UUID
    key: str
    name: str
    description: str | None = None
    permissions: list[str]
    #: Системная роль: полный набор прав, изменение и удаление запрещены.
    is_system: bool
    #: Сколько пользователей держат роль — чтобы удаление не было вслепую.
    user_count: int = 0
    created_at: datetime


class RoleRefOut(APIModel):
    """Короткая ссылка на роль в карточке пользователя."""

    id: uuid.UUID
    key: str
    name: str
    is_system: bool


# --- Пользователи -----------------------------------------------------------


class AdminUserOut(APIModel):
    """Пользователь в административном списке."""

    id: uuid.UUID
    email: str
    full_name: str | None = None
    is_active: bool
    #: Держит системную роль — полный доступ к администрированию.
    is_platform_admin: bool
    roles: list[RoleRefOut] = Field(default_factory=list)
    #: Остаток личного баланса в рублях.
    balance_rub: float = 0.0
    last_login_at: datetime | None = None
    created_at: datetime


class AdminUserPage(BaseModel):
    items: list[AdminUserOut]
    total: int
    has_more: bool


class UserRolesIn(BaseModel):
    """Полный набор ролей пользователя — список заменяется целиком."""

    role_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class UserActiveIn(BaseModel):
    is_active: bool


class BalanceTopUpIn(BaseModel):
    """Ручное пополнение личного баланса пользователя.

    Сумма приходит `Decimal`: деньги нигде в системе не проходят через
    двоичную дробь, и граница API — не исключение.
    """

    amount_rub: Decimal = Field(gt=0, le=1_000_000)
    description: str | None = Field(default=None, max_length=300)


class UserBalanceOut(BaseModel):
    """Личный баланс пользователя и движения по нему.

    Журнал описан тем же DTO, что и в личном кабинете пользователя
    (`app/schemas/billing.py`): движение по балансу — одна сущность, и
    двух её описаний в системе быть не должно.
    """

    user_id: uuid.UUID
    email: str
    amount_rub: float
    entries: list[PersonalBalanceEntryOut]


# --- Секреты и статистика ---------------------------------------------------


class SecretIn(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=4000)
    description: str | None = Field(default=None, max_length=500)


class SecretOut(BaseModel):
    key: str
    description: str | None = None
    hint: str | None = None
    is_active: bool
    updated_at: datetime


class AuditLogOut(APIModel):
    id: uuid.UUID
    action: str
    actor_user_id: uuid.UUID | None = None
    company_id: uuid.UUID | None = None
    target_type: str | None = None
    target_id: str | None = None
    ip_address: str | None = None
    payload: dict[str, Any]
    created_at: datetime


class AuditPage(BaseModel):
    """Страница журнала аудита."""

    items: list[AuditLogOut]
    total: int
    has_more: bool


class PlatformStatsOut(BaseModel):
    users: int
    companies: int
    projects: int
    runs_last_30d: int
    cost_last_30d_usd: float
    active_agents: int
    active_tools: int
