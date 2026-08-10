"""Диалог в проекте: приём сообщений и запуск хода Alex.

HTTP-запрос на отправку сообщения делает минимум работы: проверяет баланс,
сохраняет реплику пользователя, создаёт «ход» (`Run`) и ставит задачу в
очередь. Сама работа агентов идёт в воркере — она длится минуты, и держать
на ней веб-соединение нельзя.

    POST /messages ──▶ [user Message] + [Run: queued] ──▶ очередь arq
                                   │
                                   └──▶ клиент подписывается на SSE-поток хода
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.usage import UsageService
from app.core.errors import Conflict, NotFound, ValidationError
from app.core.logging import get_logger
from app.db.models import (
    Message,
    MessageRole,
    MessageStatus,
    Project,
    Run,
    RunStatus,
    StoredFile,
    User,
)
from app.db.models.enums import TERMINAL_RUN_STATUSES
from app.services.run_recovery import RunRecoveryService

log = get_logger(__name__)

MAX_MESSAGE_CHARS = 20_000
MAX_ATTACHMENTS = 10


class ConversationService:
    """Работа с сообщениями проекта."""

    def __init__(
        self,
        session: AsyncSession,
        usage: UsageService,
        recovery: RunRecoveryService | None = None,
    ) -> None:
        self._session = session
        self._usage = usage
        self._recovery = recovery

    async def send_message(
        self,
        *,
        project: Project,
        author: User,
        content: str,
        attachment_ids: list[UUID] | None = None,
    ) -> tuple[Message, Run]:
        """Сохраняет сообщение пользователя и создаёт ход Alex."""
        text = content.strip()
        attachments = await self._resolve_attachments(project, attachment_ids or [])
        if not text and not attachments:
            raise ValidationError("Сообщение не может быть пустым")
        if len(text) > MAX_MESSAGE_CHARS:
            raise ValidationError(
                f"Сообщение слишком длинное (максимум {MAX_MESSAGE_CHARS} символов)"
            )

        await self._assert_no_active_run(project.id)
        budget_rub = await self._usage.assert_can_start_run(project.company_id)

        position = await self._next_position(project.id)
        user_message = Message(
            project_id=project.id,
            company_id=project.company_id,
            author_user_id=author.id,
            role=MessageRole.user,
            content=text,
            status=MessageStatus.completed,
            position=position,
            attachments=attachments,
        )
        self._session.add(user_message)
        await self._session.flush()

        run = Run(
            project_id=project.id,
            company_id=project.company_id,
            created_by=author.id,
            trigger_message_id=user_message.id,
            title=text[:300] or "Работа с файлами",
            user_input=text,
            status=RunStatus.queued,
            budget={"max_cost_rub": budget_rub},
        )
        self._session.add(run)
        await self._session.flush()

        log.info(
            "message_accepted",
            project_id=str(project.id),
            run_id=str(run.id),
            attachments=len(attachments),
        )
        return user_message, run

    async def find_active_run(self, project_id: UUID) -> Run | None:
        """Текущий незавершённый ход проекта, если он есть."""
        result = await self._session.execute(
            select(Run)
            .where(
                Run.project_id == project_id,
                Run.status.notin_(list(TERMINAL_RUN_STATUSES)),
            )
            .order_by(desc(Run.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _assert_no_active_run(self, project_id: UUID) -> None:
        """Один активный ход на проект.

        Иначе два хода будут одновременно писать в один диалог, и история
        станет некорректной для обоих.

        Прежде чем отказать, проверяем, жив ли найденный ход: потерянный ход
        (умерший воркер, пропавшая задача очереди) иначе блокировал бы проект
        навсегда — пользователь не мог бы ни продолжить, ни начать заново.
        """
        run = await self.find_active_run(project_id)
        if run is None:
            return
        if self._recovery is not None and await self._recovery.recover_run(run):
            log.info("stale_run_recovered_on_send", run_id=str(run.id))
            return
        raise Conflict("Alex уже работает над предыдущим сообщением в этом проекте")

    async def _resolve_attachments(
        self, project: Project, attachment_ids: list[UUID]
    ) -> list[dict[str, str]]:
        """Проверяет, что вложения принадлежат той же компании."""
        if not attachment_ids:
            return []
        if len(attachment_ids) > MAX_ATTACHMENTS:
            raise ValidationError(f"Не более {MAX_ATTACHMENTS} файлов в одном сообщении")

        rows = await self._session.execute(
            select(StoredFile).where(
                StoredFile.id.in_(attachment_ids),
                StoredFile.company_id == project.company_id,
            )
        )
        files = list(rows.scalars())
        if len(files) != len(set(attachment_ids)):
            raise NotFound("Часть файлов не найдена")

        return [
            {
                "file_id": str(item.id),
                "filename": item.filename,
                "content_type": item.content_type,
                "size_bytes": str(item.size_bytes),
            }
            for item in files
        ]

    async def _next_position(self, project_id: UUID) -> int:
        from sqlalchemy import func

        current = await self._session.scalar(
            select(func.max(Message.position)).where(Message.project_id == project_id)
        )
        return int(current or 0) + 1

    async def list_messages(
        self, project_id: UUID, *, limit: int = 50, before_position: int | None = None
    ) -> list[Message]:
        """Страница истории диалога (от новых к старым, возвращается в прямом порядке)."""
        statement = (
            select(Message)
            .where(Message.project_id == project_id)
            .order_by(desc(Message.position))
            .limit(min(limit, 200))
        )
        if before_position is not None:
            statement = statement.where(Message.position < before_position)

        rows = await self._session.execute(statement)
        return list(reversed(rows.scalars().all()))

    async def create_assistant_placeholder(self, run: Run) -> Message:
        """Создаёт пустое сообщение Alex, которое наполняется в ходе работы.

        Плейсхолдер нужен, чтобы у потоковых событий был стабильный
        `message_id` ещё до появления первого токена.
        """
        position = await self._next_position(run.project_id)
        message = Message(
            project_id=run.project_id,
            company_id=run.company_id,
            role=MessageRole.assistant,
            content="",
            status=MessageStatus.streaming,
            position=position,
            run_id=run.id,
        )
        self._session.add(message)
        await self._session.flush()
        return message

    async def get_run_messages(self, run_id: UUID) -> list[Message]:
        rows = await self._session.execute(
            select(Message).where(Message.run_id == run_id).order_by(Message.position)
        )
        return list(rows.scalars())
