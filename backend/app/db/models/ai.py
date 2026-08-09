"""AI-инфраструктура: модели, агенты, инструменты и их связи.

Ключевое архитектурное решение: **агенты и инструменты — это данные, а не код**.
Добавление 31-го агента не требует деплоя: администратор создаёт запись в БД.
Код содержит только рантайм (как выполнять) и реализации инструментов.
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import AgentCategory

ALEX_AGENT_KEY = "alex"


class AIModel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Описание доступной LLM-модели.

    Цены хранятся за 1M токенов — так их публикуют провайдеры, и это
    позволяет считать стоимость запуска без обращения к внешнему API.
    """

    __tablename__ = "ai_models"
    __table_args__ = (
        UniqueConstraint("provider", "model_key", name="uq_ai_models_provider_model_key"),
    )

    provider: Mapped[str] = mapped_column(String(64), default="openrouter", nullable=False)
    model_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    input_price_per_1m: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    output_price_per_1m: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    context_window: Mapped[int] = mapped_column(Integer, default=128_000, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=8_192, nullable=False)

    supports_tools: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    supports_json_mode: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Tool(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Инструмент, доступный агентам.

    `implementation` указывает на класс в реестре `app.ai.tools.registry`.
    Всё остальное — конфигурация, редактируемая через админ-панель.
    """

    __tablename__ = "tools"

    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    implementation: Mapped[str] = mapped_column(String(64), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    max_calls_per_run: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    # Оценка стоимости одного вызова — учитывается в бюджете запуска.
    cost_per_call_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class Agent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """AI-агент.

    Alex — системный агент (`is_system=True`): его нельзя удалить, только
    редактировать. Остальные агенты полностью управляются администратором.
    """

    __tablename__ = "agents"

    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(64), default=AgentCategory.strategy, nullable=False
    )

    # Две картинки агента: анфас (обычное состояние) и «думающая» — её
    # интерфейс показывает, пока агент работает над задачей.
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    avatar_thinking_url: Mapped[str | None] = mapped_column(String(1024))
    # Загруженные через админ-панель файлы аватарок. Ссылки выше при загрузке
    # указывают на маршрут выдачи изображения; администратор может вместо
    # загрузки вписать и внешний адрес — тогда файла нет, а ссылка есть.
    avatar_file_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("files.id", ondelete="SET NULL")
    )
    avatar_thinking_file_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("files.id", ondelete="SET NULL")
    )
    accent_color: Mapped[str | None] = mapped_column(String(16))

    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    # Что агент умеет — этот текст видит Alex при планировании.
    capabilities: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    # Ожидаемая структура результата (описание в свободной форме + json schema).
    output_contract: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    model_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("ai_models.id", ondelete="SET NULL")
    )
    temperature: Mapped[float] = mapped_column(Float, default=0.4, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=4_096, nullable=False)
    max_tool_iterations: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)

    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Настройки доступа: минимальный тариф и роли, которым доступен агент.
    access: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # Прочие настройки поведения (стиль ответа, язык, глубина проработки).
    behavior: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    model: Mapped[AIModel | None] = relationship(lazy="selectin")
    tool_links: Mapped[list[AgentTool]] = relationship(
        back_populates="agent", cascade="all, delete-orphan", lazy="selectin"
    )
    knowledge_links: Mapped[list[AgentKnowledgeBase]] = relationship(
        back_populates="agent", cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def is_alex(self) -> bool:
        return self.key == ALEX_AGENT_KEY


class AgentTool(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Подключение инструмента к агенту с локальным переопределением конфигурации."""

    __tablename__ = "agent_tools"
    __table_args__ = (UniqueConstraint("agent_id", "tool_id", name="uq_agent_tools_agent_tool"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), index=True
    )
    tool_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tools.id", ondelete="CASCADE"), index=True
    )
    config_override: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="tool_links")
    tool: Mapped[Tool] = relationship(lazy="selectin")


class AgentKnowledgeBase(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Подключение базы знаний к агенту."""

    __tablename__ = "agent_knowledge_bases"
    __table_args__ = (
        UniqueConstraint("agent_id", "knowledge_base_id", name="uq_agent_knowledge_agent_kb"),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("knowledge_bases.id", ondelete="CASCADE"), index=True
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="knowledge_links")
    knowledge_base: Mapped[KnowledgeBase] = relationship(lazy="selectin")  # noqa: F821
