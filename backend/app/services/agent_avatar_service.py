"""Аватарки агентов: загрузка, выдача и снятие.

У каждого агента две картинки: анфас (обычное состояние) и «думающая» —
её интерфейс показывает, пока агент работает над задачей. Обе загружаются
администратором и хранятся как файлы платформы, а не как ссылки на чужие
сайты: внешний адрес может исчезнуть или начать отдавать что угодно.

Бакет приватный, публичных ссылок в нём нет, поэтому картинку отдаёт
собственный маршрут `/agents/{id}/avatar/{variant}`. В `avatar_url` агента
пишется путь к этому маршруту с версией файла в запросе — при замене
картинки адрес меняется, и браузер не показывает старую из кэша.
"""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import NotFound, ValidationError
from app.core.logging import get_logger
from app.db.models import Agent, FilePurpose, StoredFile, User
from app.services.file_service import FileService

log = get_logger(__name__)

#: Форматы аватарок. SVG нет намеренно: это исполняемый документ.
ALLOWED_AVATAR_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
MAX_AVATAR_SIZE_BYTES = 2 * 1024 * 1024


class AvatarVariant(StrEnum):
    """Какую из двух картинок агента меняем."""

    default = "default"
    thinking = "thinking"

    @property
    def file_field(self) -> str:
        return "avatar_file_id" if self is AvatarVariant.default else "avatar_thinking_file_id"

    @property
    def url_field(self) -> str:
        return "avatar_url" if self is AvatarVariant.default else "avatar_thinking_url"


class AgentAvatarService:
    """Операции с аватарками агентов."""

    def __init__(self, session: AsyncSession, files: FileService, settings: Settings) -> None:
        self._session = session
        self._files = files
        self._settings = settings

    async def set(
        self,
        agent: Agent,
        variant: AvatarVariant,
        *,
        uploader: User,
        data: bytes,
        filename: str,
        content_type: str,
    ) -> Agent:
        """Загружает картинку и делает её аватаркой агента."""
        if len(data) > MAX_AVATAR_SIZE_BYTES:
            raise ValidationError(f"Аватарка больше {MAX_AVATAR_SIZE_BYTES // (1024 * 1024)} МБ")

        stored = await self._files.upload(
            company_id=None,
            project_id=None,
            uploader=uploader,
            data=data,
            filename=filename,
            content_type=content_type,
            # Картинка агента — не документ: в списке файлов для баз знаний
            # ей делать нечего.
            purpose=FilePurpose.agent_avatar,
        )
        # Тип определяется по содержимому уже внутри загрузки: заявленный
        # клиентом Content-Type здесь ничего не решает.
        if stored.content_type not in ALLOWED_AVATAR_TYPES:
            raise ValidationError(
                "Аватарка должна быть изображением PNG, JPEG или WebP",
                details={"content_type": stored.content_type},
            )

        previous_id = getattr(agent, variant.file_field)
        setattr(agent, variant.file_field, stored.id)
        # Версией адреса служит контрольная сумма файла; если её нет,
        # подставляем идентификатор — он тоже меняется вместе с картинкой.
        version = stored.checksum or stored.id.hex
        setattr(agent, variant.url_field, self._avatar_path(agent.id, variant, version))
        agent.version += 1
        await self._session.flush()

        await self._drop_unused_file(previous_id)
        log.info("agent_avatar_set", agent_key=agent.key, variant=variant.value)
        return agent

    async def clear(self, agent: Agent, variant: AvatarVariant) -> Agent:
        """Снимает аватарку агента; интерфейс вернётся к инициалам."""
        previous_id = getattr(agent, variant.file_field)
        setattr(agent, variant.file_field, None)
        setattr(agent, variant.url_field, None)
        agent.version += 1
        await self._session.flush()

        await self._drop_unused_file(previous_id)
        log.info("agent_avatar_cleared", agent_key=agent.key, variant=variant.value)
        return agent

    async def load(self, agent_id: UUID, variant: AvatarVariant) -> tuple[bytes, str]:
        """Содержимое аватарки и её MIME-тип."""
        agent = await self._session.get(Agent, agent_id)
        if agent is None:
            raise NotFound("Агент не найден")

        file_id = getattr(agent, variant.file_field)
        stored = await self._session.get(StoredFile, file_id) if file_id else None
        if stored is None:
            raise NotFound("Аватарка не задана")

        return await self._files.read(stored), stored.content_type

    def _avatar_path(self, agent_id: UUID, variant: AvatarVariant, version: str) -> str:
        """Путь к маршруту выдачи. Версия в запросе обходит кэш браузера."""
        return (
            f"{self._settings.api_prefix}/agents/{agent_id}/avatar/{variant.value}?v={version[:12]}"
        )

    async def _drop_unused_file(self, file_id: UUID | None) -> None:
        """Удаляет файл прежней аватарки, если на него больше никто не ссылается.

        Одинаковые изображения дедуплицируются при загрузке, поэтому один
        файл может быть аватаркой сразу нескольких агентов — удалять его,
        не проверив ссылки, значит сломать чужую картинку.
        """
        if file_id is None:
            return

        still_used = await self._session.scalar(
            select(Agent.id)
            .where(or_(Agent.avatar_file_id == file_id, Agent.avatar_thinking_file_id == file_id))
            .limit(1)
        )
        if still_used is not None:
            return

        stored = await self._session.get(StoredFile, file_id)
        if stored is not None:
            await self._files.delete(stored)
