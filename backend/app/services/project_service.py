"""Проекты.

Проект — это чат с Alex по конкретной бизнес-задаче: в нём копится история
диалога, файлы, результаты работы агентов и созданные документы.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.db.models import Message, Project, ProjectStatus, Run, User


class ProjectService:
    """Создание и ведение проектов."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        company_id: UUID,
        creator: User,
        name: str,
        description: str | None = None,
        goal: str | None = None,
    ) -> Project:
        """Создаёт проект. Количество проектов не ограничено."""
        clean_name = name.strip()
        if not clean_name:
            raise ValidationError("Название проекта не может быть пустым")

        project = Project(
            company_id=company_id,
            created_by=creator.id,
            name=clean_name[:200],
            description=description,
            goal=goal,
        )
        self._session.add(project)
        await self._session.flush()
        return project

    async def list_for_company(
        self, company_id: UUID, *, status: ProjectStatus | None = ProjectStatus.active
    ) -> list[dict[str, object]]:
        """Список проектов со сводкой активности для дашборда.

        `status = None` — все проекты. Архив показывается отдельным списком,
        а не примешивается к активным: это разные режимы работы, и в общей
        куче архивный проект выглядит рабочим.
        """
        statement = (
            select(
                Project,
                func.count(Message.id).label("message_count"),
                func.max(Message.created_at).label("last_activity"),
            )
            .outerjoin(Message, Message.project_id == Project.id)
            .where(Project.company_id == company_id)
            .group_by(Project.id)
            .order_by(desc(func.coalesce(func.max(Message.created_at), Project.created_at)))
        )
        if status is not None:
            statement = statement.where(Project.status == status)

        rows = await self._session.execute(statement)
        return [
            {
                "project": project,
                "message_count": int(message_count or 0),
                "last_activity": last_activity or project.created_at,
            }
            for project, message_count, last_activity in rows.all()
        ]

    async def update(self, project: Project, **fields: object) -> Project:
        editable = {"name", "description", "goal", "context"}
        for key, value in fields.items():
            if key in editable and value is not None:
                setattr(project, key, value)
        await self._session.flush()
        return project

    async def archive(self, project: Project) -> Project:
        project.status = ProjectStatus.archived
        await self._session.flush()
        return project

    async def restore(self, project: Project) -> Project:
        project.status = ProjectStatus.active
        await self._session.flush()
        return project

    async def delete(self, project: Project) -> None:
        """Удаляет проект вместе с перепиской и ходами.

        Что переживает удаление и почему:
          * загруженные файлы остаются файлами компании (`project_id`
            обнуляется) — их могли приложить и в другие проекты, и человек
            вправе переиспользовать их дальше;
          * записи потребления остаются в биллинге: счёт за уже выполненную
            работу не должен меняться от уборки в проектах.
        Всё остальное — сообщения, ходы, шаги и события — удаляется каскадом.
        """
        await self._session.delete(project)
        await self._session.flush()

    async def stats(self, project_id: UUID) -> dict[str, object]:
        """Сводка по проекту: сообщения, ходы, суммарная стоимость."""
        messages = await self._session.scalar(
            select(func.count(Message.id)).where(Message.project_id == project_id)
        )
        runs = await self._session.scalar(
            select(func.count(Run.id)).where(Run.project_id == project_id)
        )
        cost = await self._session.scalar(
            select(func.coalesce(func.sum(Run.cost_rub), 0.0)).where(Run.project_id == project_id)
        )
        return {
            "messages": int(messages or 0),
            "runs": int(runs or 0),
            "cost_rub": round(float(cost or 0.0), 4),
        }
