"""Маршруты проектов и диалога с Alex.

Проект — это чат. Отправка сообщения не выполняет работу синхронно: она
создаёт ход и ставит его в очередь, после чего клиент подписывается на
SSE-поток и видит процесс в реальном времени.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.api.deps import (
    AuditDep,
    CompanyAccessDep,
    ConversationServiceDep,
    ProjectRead,
    ProjectServiceDep,
    ProjectWrite,
    RateLimiterDep,
    RunRecoveryDep,
    SettingsDep,
    client_ip,
)
from app.core.errors import PermissionDenied, QuotaExceeded
from app.db.models import CompanyRole, ProjectStatus
from app.schemas.chat import ActiveRunOut, MessageOut, SendMessageIn, SendMessageOut
from app.schemas.common import OkResponse
from app.schemas.workspace import (
    ProjectCreatedOut,
    ProjectCreateIn,
    ProjectOut,
    ProjectStatsOut,
    ProjectSummaryOut,
    ProjectUpdateIn,
)
from app.services.audit_service import AuditAction
from app.workers.queue import enqueue_turn

router = APIRouter(tags=["projects"])


@router.post(
    "/companies/{company_id}/projects",
    response_model=ProjectCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_project(
    company_id: UUID,
    payload: ProjectCreateIn,
    request: Request,
    access: CompanyAccessDep,
    projects: ProjectServiceDep,
    conversations: ConversationServiceDep,
    audit: AuditDep,
) -> ProjectCreatedOut:
    """Создаёт проект. Можно сразу отправить первое сообщение Alex.

    Нехватка денег на балансе не отменяет создание проекта: у новой компании
    баланс нулевой, и иначе онбординг заканчивался бы ошибкой вместо рабочего
    чата. Проект создаётся, ход не стартует, а причина возвращается клиенту.
    """
    access.require(CompanyRole.member)

    project = await projects.create(
        company_id=company_id,
        creator=access.user,
        name=payload.name,
        description=payload.description,
        goal=payload.goal,
    )
    await audit.record(
        AuditAction.project_created,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="project",
        target_id=project.id,
        ip_address=client_ip(request),
    )

    created = ProjectCreatedOut.model_validate(project)
    if not payload.first_message:
        return created

    try:
        _, run = await conversations.send_message(
            project=project, author=access.user, content=payload.first_message
        )
    except QuotaExceeded as exc:
        return created.model_copy(update={"first_message_error": exc.message})

    await enqueue_turn(run.id)
    return created.model_copy(update={"run_id": run.id})


@router.get("/companies/{company_id}/projects", response_model=list[ProjectSummaryOut])
async def list_projects(
    company_id: UUID,
    access: CompanyAccessDep,
    projects: ProjectServiceDep,
    status_filter: ProjectStatus = Query(default=ProjectStatus.active, alias="status"),
) -> list[ProjectSummaryOut]:
    """Проекты компании со сводкой активности.

    По умолчанию — активные. Архив запрашивается явно (`status=archived`)
    и показывается отдельным списком.
    """
    rows = await projects.list_for_company(company_id, status=status_filter)
    return [
        ProjectSummaryOut(
            project=ProjectOut.model_validate(row["project"]),
            message_count=int(row["message_count"]),
            last_activity=row["last_activity"],
        )
        for row in rows
    ]


@router.get("/projects/{project_id}", response_model=ProjectOut)
async def get_project(context: ProjectRead) -> ProjectOut:
    project, _ = context
    return ProjectOut.model_validate(project)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
async def update_project(
    payload: ProjectUpdateIn,
    request: Request,
    context: ProjectWrite,
    projects: ProjectServiceDep,
    audit: AuditDep,
) -> ProjectOut:
    project, access = context
    updated = await projects.update(project, **payload.model_dump(exclude_none=True))
    await audit.record(
        AuditAction.project_updated,
        actor_user_id=access.user.id,
        company_id=project.company_id,
        target_type="project",
        target_id=project.id,
        ip_address=client_ip(request),
    )
    return ProjectOut.model_validate(updated)


@router.post("/projects/{project_id}/archive", response_model=ProjectOut)
async def archive_project(
    request: Request, context: ProjectWrite, projects: ProjectServiceDep, audit: AuditDep
) -> ProjectOut:
    project, access = context
    archived = await projects.archive(project)
    await audit.record(
        AuditAction.project_archived,
        actor_user_id=access.user.id,
        company_id=project.company_id,
        target_type="project",
        target_id=project.id,
        ip_address=client_ip(request),
    )
    return ProjectOut.model_validate(archived)


@router.post("/projects/{project_id}/restore", response_model=ProjectOut)
async def restore_project(context: ProjectWrite, projects: ProjectServiceDep) -> ProjectOut:
    project, _ = context
    return ProjectOut.model_validate(await projects.restore(project))


@router.delete("/projects/{project_id}", response_model=OkResponse)
async def delete_project(
    request: Request, context: ProjectWrite, projects: ProjectServiceDep, audit: AuditDep
) -> OkResponse:
    """Удаляет проект вместе с перепиской.

    Удалить может администратор компании или автор проекта: остальные
    участники могут его архивировать, но не уничтожать чужую работу.
    """
    project, access = context
    if not access.can_manage_members and project.created_by != access.user.id:
        raise PermissionDenied("Удалить проект может его автор или администратор компании")

    project_id, project_name = project.id, project.name
    await projects.delete(project)
    await audit.record(
        AuditAction.project_deleted,
        actor_user_id=access.user.id,
        company_id=access.company.id,
        target_type="project",
        target_id=project_id,
        ip_address=client_ip(request),
        payload={"name": project_name},
    )
    return OkResponse(message="Проект удалён")


@router.get("/projects/{project_id}/stats", response_model=ProjectStatsOut)
async def project_stats(context: ProjectRead, projects: ProjectServiceDep) -> ProjectStatsOut:
    """Сводка проекта: сообщения, ходы, стоимость."""
    project, _ = context
    return ProjectStatsOut(**await projects.stats(project.id))


# --- Диалог -----------------------------------------------------------------


@router.get("/projects/{project_id}/messages", response_model=list[MessageOut])
async def list_messages(
    context: ProjectRead,
    conversations: ConversationServiceDep,
    limit: int = Query(default=50, ge=1, le=200),
    before_position: int | None = Query(default=None, ge=1),
) -> list[MessageOut]:
    """История диалога проекта."""
    project, _ = context
    messages = await conversations.list_messages(
        project.id, limit=limit, before_position=before_position
    )
    return [MessageOut.model_validate(message) for message in messages]


@router.post(
    "/projects/{project_id}/messages",
    response_model=SendMessageOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def send_message(
    payload: SendMessageIn,
    request: Request,
    context: ProjectWrite,
    conversations: ConversationServiceDep,
    audit: AuditDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
) -> SendMessageOut:
    """Отправляет сообщение Alex и запускает ход.

    Возвращает 202: работа принята, но ещё не выполнена. Ответ появится
    в SSE-потоке `/runs/{run_id}/stream`.
    """
    project, access = context
    await limiter.enforce(f"runs:company:{project.company_id}", settings.rate_limit_runs)

    message, run = await conversations.send_message(
        project=project,
        author=access.user,
        content=payload.content,
        attachment_ids=payload.attachment_ids,
    )
    await enqueue_turn(run.id)

    await audit.record(
        AuditAction.message_sent,
        actor_user_id=access.user.id,
        company_id=project.company_id,
        target_type="project",
        target_id=project.id,
        ip_address=client_ip(request),
        payload={"run_id": str(run.id), "attachments": len(payload.attachment_ids)},
    )
    return SendMessageOut(message=MessageOut.model_validate(message), run_id=run.id)


@router.get("/projects/{project_id}/active-run", response_model=ActiveRunOut)
async def active_run(
    context: ProjectRead,
    conversations: ConversationServiceDep,
    recovery: RunRecoveryDep,
) -> ActiveRunOut:
    """Текущий активный ход, если он есть.

    Нужен клиенту при перезагрузке страницы, чтобы заново подписаться на поток
    незавершённого хода и не потерять ответ Alex.

    Здесь же закрывается потерянный ход: именно этот запрос открывает экран
    проекта, и подписываться на поток мёртвого хода бессмысленно — интерфейс
    остался бы с вечной плашкой работы.
    """
    project, _ = context
    run = await conversations.find_active_run(project.id)
    if run is not None and await recovery.recover_run(run):
        return ActiveRunOut(run_id=None, status=None)
    return ActiveRunOut(run_id=run.id if run else None, status=run.status if run else None)
