"""Публичная витрина агентов.

Пользователь видит, кто входит в команду Alex, но не видит системные промпты,
настройки моделей и внутреннюю конфигурацию — это часть интеллектуальной
собственности платформы и потенциальная поверхность для prompt injection.
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, DBDep
from app.db.models import Agent
from app.schemas.admin import AgentPublicOut

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("", response_model=list[AgentPublicOut])
async def list_public_agents(user: CurrentUser, session: DBDep) -> list[AgentPublicOut]:
    """Активные агенты платформы."""
    rows = await session.execute(
        select(Agent).where(Agent.is_active.is_(True)).order_by(Agent.sort_order, Agent.name)
    )
    return [AgentPublicOut.model_validate(agent) for agent in rows.scalars()]
