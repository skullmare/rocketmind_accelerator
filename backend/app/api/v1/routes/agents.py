"""Публичная витрина агентов.

Пользователь видит, кто входит в команду Alex, но не видит системные промпты,
настройки моделей и внутреннюю конфигурацию — это часть интеллектуальной
собственности платформы и потенциальная поверхность для prompt injection.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.api.deps import AgentAvatarDep, CurrentUser, DBDep
from app.db.models import Agent
from app.schemas.admin import AgentPublicOut
from app.services.agent_avatar_service import AvatarVariant

router = APIRouter(prefix="/agents", tags=["agents"])

#: Аватарка живёт в кэше браузера сутки. Замена картинки меняет версию
#: в адресе, поэтому долгий кэш не мешает обновлению.
AVATAR_CACHE_CONTROL = "public, max-age=86400"


@router.get("", response_model=list[AgentPublicOut])
async def list_public_agents(user: CurrentUser, session: DBDep) -> list[AgentPublicOut]:
    """Активные агенты платформы."""
    rows = await session.execute(
        select(Agent).where(Agent.is_active.is_(True)).order_by(Agent.sort_order, Agent.name)
    )
    return [AgentPublicOut.model_validate(agent) for agent in rows.scalars()]


@router.get("/{agent_id}/avatar/{variant}", response_class=Response)
async def get_agent_avatar(
    agent_id: UUID, variant: AvatarVariant, avatars: AgentAvatarDep
) -> Response:
    """Отдаёт аватарку агента.

    Маршрут намеренно открыт: аватарки — это оформление платформы, одинаковое
    для всех, и картинку нужно показывать тегом `<img>`, который не носит
    с собой сессионную куку между доменами. Ничего, кроме самого
    изображения, здесь не выдаётся.
    """
    data, content_type = await avatars.load(agent_id, variant)
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": AVATAR_CACHE_CONTROL},
    )
