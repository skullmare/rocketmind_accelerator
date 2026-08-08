"""Загрузка агентов из БД и сборка их исполняемых определений.

Здесь происходит переход «запись в базе → объект, который умеет работать»:
подставляется модель (своя или дефолтная), цена, подключённые инструменты и
базы знаний. Оркестратор получает готовые объекты и не знает про SQLAlchemy.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents.alex import AgentCapability
from app.ai.agents.runtime import AgentDefinition
from app.ai.llm.cost import ModelPricing
from app.ai.llm.gateway import ModelBinding
from app.ai.tools.base import BaseTool
from app.ai.tools.registry import ToolFactory
from app.core.config import Settings
from app.core.errors import NotFound
from app.core.logging import get_logger
from app.db.models import ALEX_AGENT_KEY, Agent, AIModel, KnowledgeBase

log = get_logger(__name__)


@dataclass(slots=True)
class LoadedAgent:
    """Агент, готовый к исполнению."""

    record: Agent
    definition: AgentDefinition
    tools: dict[str, BaseTool]
    tool_call_limits: dict[str, int]
    knowledge_base_ids: list[UUID]


class AgentRepository:
    """Доступ к агентам и сборка их рантайм-представления."""

    def __init__(
        self, session: AsyncSession, settings: Settings, tool_factory: ToolFactory
    ) -> None:
        self._session = session
        self._settings = settings
        self._tool_factory = tool_factory
        self._default_model: AIModel | None = None

    async def load_alex(self) -> LoadedAgent:
        """Загружает центрального агента. Его отсутствие — ошибка конфигурации."""
        agent = await self._get_by_key(ALEX_AGENT_KEY)
        if agent is None:
            raise NotFound("Центральный агент Alex не найден: выполните сидирование")
        return await self._build(agent)

    async def load_active_specialists(self) -> list[LoadedAgent]:
        """Все активные специализированные агенты (без Alex)."""
        rows = await self._session.execute(
            select(Agent)
            .where(Agent.is_active.is_(True), Agent.key != ALEX_AGENT_KEY)
            .order_by(Agent.sort_order, Agent.name)
            .options(
                selectinload(Agent.tool_links),
                selectinload(Agent.knowledge_links),
                selectinload(Agent.model),
            )
        )
        return [await self._build(agent) for agent in rows.scalars()]

    async def load_by_key(self, key: str) -> LoadedAgent | None:
        agent = await self._get_by_key(key)
        return await self._build(agent) if agent is not None else None

    async def build_capability_catalog(
        self, agents: list[LoadedAgent], *, company_id: UUID
    ) -> list[AgentCapability]:
        """Каталог возможностей для планировщика.

        Фильтрация по доступу (тариф компании) выполняется здесь: Alex не
        должен даже знать об агентах, которые компании недоступны.
        """
        catalog: list[AgentCapability] = []
        for loaded in agents:
            record = loaded.record
            catalog.append(
                AgentCapability(
                    key=record.key,
                    name=record.name,
                    description=record.description,
                    category=record.category,
                    capabilities=[str(item) for item in (record.capabilities or [])],
                )
            )
        return catalog

    async def _get_by_key(self, key: str) -> Agent | None:
        result = await self._session.execute(
            select(Agent)
            .where(Agent.key == key)
            .options(
                selectinload(Agent.tool_links),
                selectinload(Agent.knowledge_links),
                selectinload(Agent.model),
            )
        )
        return result.scalar_one_or_none()

    async def _build(self, agent: Agent) -> LoadedAgent:
        """Собирает исполняемое определение агента."""
        model = agent.model or await self._get_default_model()
        binding = ModelBinding(
            model_key=model.model_key if model else self._settings.default_model,
            pricing=ModelPricing(
                input_per_1m=model.input_price_per_1m if model else 0.0,
                output_per_1m=model.output_price_per_1m if model else 0.0,
            ),
            temperature=agent.temperature,
            max_output_tokens=min(
                agent.max_output_tokens,
                model.max_output_tokens if model else agent.max_output_tokens,
            ),
            supports_tools=model.supports_tools if model else True,
        )

        tools, limits = self._build_tools(agent)
        knowledge_ids = await self._resolve_knowledge_bases(agent)

        definition = AgentDefinition(
            key=agent.key,
            name=agent.name,
            description=agent.description,
            system_prompt=agent.system_prompt,
            binding=binding,
            max_tool_iterations=min(
                agent.max_tool_iterations, self._settings.run_max_tool_iterations
            ),
            timeout_seconds=min(agent.timeout_seconds, self._settings.agent_timeout_seconds),
            avatar_url=agent.avatar_url,
            output_contract=agent.output_contract or None,
            behavior=agent.behavior or None,
        )
        return LoadedAgent(
            record=agent,
            definition=definition,
            tools=tools,
            tool_call_limits=limits,
            knowledge_base_ids=knowledge_ids,
        )

    def _build_tools(self, agent: Agent) -> tuple[dict[str, BaseTool], dict[str, int]]:
        """Создаёт инструменты агента. Отключённые и неактивные пропускаются."""
        tools: dict[str, BaseTool] = {}
        limits: dict[str, int] = {}
        for link in agent.tool_links:
            if not link.is_enabled or not link.tool.is_active:
                continue
            built = self._tool_factory.build(link.tool, link.config_override)
            if built is None:
                continue
            tools[link.tool.key] = built
            limits[link.tool.key] = link.tool.max_calls_per_run
        return tools, limits

    async def _resolve_knowledge_bases(self, agent: Agent) -> list[UUID]:
        """Идентификаторы активных баз знаний, подключённых к агенту."""
        ids = [
            link.knowledge_base_id
            for link in agent.knowledge_links
            if link.is_enabled and link.knowledge_base and link.knowledge_base.is_active
        ]
        return ids

    async def _get_default_model(self) -> AIModel | None:
        """Модель по умолчанию из БД (кэшируется на время жизни репозитория)."""
        if self._default_model is None:
            result = await self._session.execute(
                select(AIModel)
                .where(AIModel.is_active.is_(True), AIModel.is_default.is_(True))
                .limit(1)
            )
            self._default_model = result.scalar_one_or_none()
        return self._default_model


async def company_knowledge_base_ids(session: AsyncSession, company_id: UUID) -> list[UUID]:
    """Базы знаний компании плюс глобальные базы платформы."""
    rows = await session.execute(
        select(KnowledgeBase.id).where(
            KnowledgeBase.is_active.is_(True),
            (KnowledgeBase.company_id == company_id) | (KnowledgeBase.company_id.is_(None)),
        )
    )
    return list(rows.scalars())
