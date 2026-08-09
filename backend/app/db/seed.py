"""Первичное наполнение системы.

Заполняет то, без чего платформа не работает: роль системного администратора,
модели, инструменты, агентов (включая Alex) и глобальную базу знаний. Скрипт
идемпотентен — его можно запускать повторно при обновлении, существующие
записи не перезаписываются, чтобы не затереть правки администратора.

Запуск: `python -m app.db.seed`
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.catalog import ALEX_SEED, SPECIALIST_SEEDS, AgentSeed
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    AIModel,
    KnowledgeBase,
    Tool,
    User,
)
from app.db.session import dispose_engine, init_engine, session_scope
from app.services.role_service import RoleService

log = get_logger(__name__)

GLOBAL_KB_SLUG = "rocketmin-methodology"


#: Стартовый набор моделей, чтобы платформа работала сразу после установки:
#: до первого захода в админ-панель каталог OpenRouter ещё не прочитан, а
#: агентам уже нужна модель по умолчанию.
#:
#: Цены — за 1M токенов, ориентир на момент установки. Фактическая стоимость
#: вызова берётся из ответа OpenRouter, а прайс подтягивается из каталога
#: провайдера кнопкой «Обновить цены» в `/admin/models`.
#:
#: Модель по умолчанию — намеренно дешёвая: агенты стартуют на ней, а
#: «тяжёлую» модель администратор назначает точечно тем агентам, где это
#: оправдано (финансовая модель, стратегия), в разделе «Агенты».
DEFAULT_MODELS: list[dict[str, object]] = [
    {
        "provider": "openrouter",
        "model_key": "openai/gpt-4.1-mini",
        "display_name": "GPT-4.1 mini",
        "description": "Модель по умолчанию: недорогая, быстрая, поддерживает инструменты.",
        "input_price_per_1m": 0.4,
        "output_price_per_1m": 1.6,
        "context_window": 128_000,
        "max_output_tokens": 8_192,
        "is_default": True,
    },
    {
        "provider": "openrouter",
        "model_key": "anthropic/claude-sonnet-4.5",
        "display_name": "Claude Sonnet 4.5",
        "description": "Для сложных задач: сильная в рассуждениях и работе с инструментами.",
        "input_price_per_1m": 3.0,
        "output_price_per_1m": 15.0,
        "context_window": 200_000,
        "max_output_tokens": 16_384,
    },
    {
        "provider": "openrouter",
        "model_key": "openai/gpt-4.1",
        "display_name": "GPT-4.1",
        "description": "Альтернативная модель общего назначения.",
        "input_price_per_1m": 2.0,
        "output_price_per_1m": 8.0,
        "context_window": 128_000,
        "max_output_tokens": 16_384,
    },
    {
        "provider": "openrouter",
        "model_key": "google/gemini-2.5-flash",
        "display_name": "Gemini 2.5 Flash",
        "description": "Быстрая модель для массовых аналитических задач.",
        "input_price_per_1m": 0.3,
        "output_price_per_1m": 2.5,
        "context_window": 1_000_000,
        "max_output_tokens": 8_192,
    },
]


DEFAULT_TOOLS: list[dict[str, object]] = [
    {
        "key": "web_search",
        "name": "Поиск в интернете",
        "description": (
            "Найди актуальную информацию в интернете: рыночные данные, статистику, "
            "новости, информацию о компаниях и конкурентах. Возвращает сводку со ссылками "
            "на источники. Формулируй запрос конкретно, указывай рынок и период."
        ),
        "config": {"max_tokens": 1500},
        "implementation": "web_search",
        "timeout_seconds": 60,
        "max_calls_per_run": 12,
        "cost_per_call_usd": 0.005,
    },
    {
        "key": "knowledge_search",
        "name": "Поиск по базе знаний",
        "description": (
            "Найди информацию в подключённых базах знаний: документах компании и "
            "методологиях Rocketmin. Используй, когда нужны внутренние данные, "
            "а не публичная информация."
        ),
        "implementation": "knowledge_search",
        "timeout_seconds": 30,
        "max_calls_per_run": 15,
        "cost_per_call_usd": 0.0,
    },
]


async def seed_system_role(session: AsyncSession, settings: Settings) -> None:
    """Создаёт роль системного администратора и назначает её первому пользователю.

    Роль существует всегда: она единственная гарантированно содержит полный
    набор прав, и без неё после установки в систему невозможно было бы
    войти как администратор. Получает её пользователь с адресом из
    `BOOTSTRAP_ADMIN_EMAIL`; если он ещё не заходил в систему, роль ему
    выдаст первый вход (`AuthService`).
    """
    roles = RoleService(session)
    await roles.ensure_system_role()

    email = settings.bootstrap_admin_email.strip().lower()
    if not email:
        return

    result = await session.execute(select(User).where(User.email == email))
    admin = result.scalar_one_or_none()
    if admin is None:
        log.info("seed_system_role_pending", email_domain=email.split("@")[-1])
        return

    await roles.grant_system_role(admin)


async def seed_models(session: AsyncSession) -> dict[str, AIModel]:
    """Создаёт модели, если их ещё нет."""
    result: dict[str, AIModel] = {}
    for payload in DEFAULT_MODELS:
        key = str(payload["model_key"])
        existing = await session.execute(select(AIModel).where(AIModel.model_key == key))
        model = existing.scalar_one_or_none()
        if model is None:
            model = AIModel(**payload)
            session.add(model)
            await session.flush()
            log.info("seed_model_created", model_key=key)
        result[key] = model
    return result


async def seed_tools(session: AsyncSession) -> dict[str, Tool]:
    """Создаёт инструменты, если их ещё нет."""
    result: dict[str, Tool] = {}
    for payload in DEFAULT_TOOLS:
        key = str(payload["key"])
        existing = await session.execute(select(Tool).where(Tool.key == key))
        tool = existing.scalar_one_or_none()
        if tool is None:
            tool = Tool(**payload)
            session.add(tool)
            await session.flush()
            log.info("seed_tool_created", tool_key=key)
        result[key] = tool
    return result


async def seed_global_knowledge_base(session: AsyncSession) -> KnowledgeBase:
    """Глобальная база знаний платформы (методологии Rocketmin)."""
    existing = await session.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.slug == GLOBAL_KB_SLUG, KnowledgeBase.company_id.is_(None)
        )
    )
    base = existing.scalar_one_or_none()
    if base is None:
        base = KnowledgeBase(
            company_id=None,
            slug=GLOBAL_KB_SLUG,
            name="Методологии Rocketmin",
            description=(
                "Общие методологии, фреймворки и шаблоны консалтинговой практики. "
                "Доступна всем компаниям только на чтение."
            ),
        )
        session.add(base)
        await session.flush()
        log.info("seed_knowledge_base_created", slug=GLOBAL_KB_SLUG)
    return base


async def seed_agent(
    session: AsyncSession,
    seed: AgentSeed,
    *,
    models: dict[str, AIModel],
    tools: dict[str, Tool],
    knowledge_base: KnowledgeBase,
    settings: Settings,
    is_system: bool = False,
) -> Agent:
    """Создаёт агента и его связи. Существующего агента не трогает."""
    existing = await session.execute(select(Agent).where(Agent.key == seed.key))
    agent = existing.scalar_one_or_none()
    if agent is not None:
        return agent

    model = models.get(settings.default_model) or next(iter(models.values()), None)

    agent = Agent(
        key=seed.key,
        name=seed.name,
        description=seed.description,
        category=seed.category,
        system_prompt=seed.system_prompt,
        capabilities=seed.capabilities,
        model_id=model.id if model else None,
        temperature=seed.temperature,
        max_output_tokens=16_384 if is_system else 8_192,
        max_tool_iterations=6 if is_system else 4,
        timeout_seconds=600 if is_system else 300,
        is_system=is_system,
        is_active=True,
        sort_order=seed.sort_order,
        accent_color="#ffcc00" if is_system else None,
    )
    session.add(agent)
    await session.flush()

    for tool_key in seed.tools:
        tool = tools.get(tool_key)
        if tool is not None:
            session.add(AgentTool(agent_id=agent.id, tool_id=tool.id))

    # Методологии платформы доступны всем агентам по умолчанию.
    session.add(AgentKnowledgeBase(agent_id=agent.id, knowledge_base_id=knowledge_base.id))
    await session.flush()
    log.info("seed_agent_created", agent_key=agent.key, is_system=is_system)
    return agent


async def run_seed() -> None:
    """Полное первичное наполнение."""
    settings = get_settings()
    configure_logging(settings)
    init_engine(settings)

    try:
        async with session_scope() as session:
            await seed_system_role(session, settings)
            models = await seed_models(session)
            tools = await seed_tools(session)
            knowledge_base = await seed_global_knowledge_base(session)

            await seed_agent(
                session,
                ALEX_SEED,
                models=models,
                tools=tools,
                knowledge_base=knowledge_base,
                settings=settings,
                is_system=True,
            )
            for seed in SPECIALIST_SEEDS:
                await seed_agent(
                    session,
                    seed,
                    models=models,
                    tools=tools,
                    knowledge_base=knowledge_base,
                    settings=settings,
                )

        log.info(
            "seed_completed",
            models=len(DEFAULT_MODELS),
            tools=len(DEFAULT_TOOLS),
            agents=len(SPECIALIST_SEEDS) + 1,
        )
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(run_seed())
