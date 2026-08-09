"""Административная панель: AI-инфраструктура, доступ и балансы.

Каждый маршрут закрыт своим правом (`app/core/permissions.py`), а права
выдаются ролями: пользователь работает ровно с теми разделами, которые
покрыты его ролями. Каждое изменение пишется в аудит.

Важно: доступ к администрированию НЕ даёт доступа к данным компаний —
здесь настраивается инфраструктура, а не читаются чужие проекты.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from sqlalchemy import func, select

from app.ai.providers.catalog import OpenRouterCatalog
from app.api.deps import (
    AdminUser,
    AgentAvatarDep,
    AgentsAdmin,
    AuditDep,
    AuditViewer,
    BillingAdmin,
    DBDep,
    FileServiceDep,
    KnowledgeAdmin,
    ModelsAdmin,
    RedisDep,
    RolesAdmin,
    RoleServiceDep,
    SettingsDep,
    ToolsAdmin,
    UserAdminDep,
    UserDirectoryReader,
    UsersAdmin,
    client_ip,
)
from app.core.errors import ValidationError
from app.core.permissions import (
    PERMISSION_DESCRIPTIONS,
    PERMISSION_LABELS,
    Permission,
)
from app.db.models import (
    Agent,
    Company,
    FilePurpose,
    Project,
    Role,
    Run,
    Tool,
    UsageRecord,
    User,
)
from app.schemas.admin import (
    AdminUserOut,
    AdminUserPage,
    AgentIn,
    AgentKnowledgeIn,
    AgentOut,
    AgentToolsIn,
    AgentUpdateIn,
    AIModelImportIn,
    AIModelOut,
    AIModelUpdateIn,
    AuditLogOut,
    AuditPage,
    BalanceTopUpIn,
    CatalogModelOut,
    DocumentFromFileIn,
    DocumentOut,
    KnowledgeBaseIn,
    KnowledgeBaseOut,
    PermissionOut,
    PlatformStatsOut,
    RoleIn,
    RoleOut,
    RoleRefOut,
    RoleUpdateIn,
    StoredFileOut,
    SyncResultOut,
    ToolIn,
    ToolOut,
    ToolUpdateIn,
    UserActiveIn,
    UserBalanceOut,
    UserRolesIn,
)
from app.schemas.billing import PersonalBalanceEntryOut
from app.schemas.common import OkResponse
from app.services.admin_service import (
    AgentAdminService,
    KnowledgeAdminService,
    ModelAdminService,
    ToolAdminService,
)
from app.services.agent_avatar_service import AvatarVariant
from app.services.audit_service import AuditAction
from app.services.user_admin_service import UserRow
from app.workers.queue import enqueue_document_ingestion

router = APIRouter(prefix="/admin", tags=["admin"])


def get_agent_admin(session: DBDep) -> AgentAdminService:
    return AgentAdminService(session)


def get_tool_admin(session: DBDep) -> ToolAdminService:
    return ToolAdminService(session)


def get_model_admin(session: DBDep) -> ModelAdminService:
    return ModelAdminService(session)


def get_knowledge_admin(session: DBDep) -> KnowledgeAdminService:
    return KnowledgeAdminService(session)


def to_agent_out(agent: Agent) -> AgentOut:
    """Собирает DTO агента вместе с подключёнными сущностями."""
    payload = AgentOut.model_validate(agent)
    payload.tool_ids = [link.tool_id for link in agent.tool_links if link.is_enabled]
    payload.knowledge_base_ids = [
        link.knowledge_base_id for link in agent.knowledge_links if link.is_enabled
    ]
    return payload


def _to_role_out(role: Role, user_count: int) -> RoleOut:
    """DTO роли вместе с числом её держателей."""
    payload = RoleOut.model_validate(role)
    payload.user_count = user_count
    return payload


def _to_user_out(row: UserRow) -> AdminUserOut:
    """DTO пользователя вместе с ролями и остатком личного баланса."""
    payload = AdminUserOut.model_validate(row.user)
    payload.roles = [RoleRefOut.model_validate(role) for role in row.roles]
    payload.balance_rub = round(float(row.balance_rub), 2)
    return payload


AgentAdminDep = Annotated[AgentAdminService, Depends(get_agent_admin)]
ToolAdminDep = Annotated[ToolAdminService, Depends(get_tool_admin)]
ModelAdminDep = Annotated[ModelAdminService, Depends(get_model_admin)]
KnowledgeAdminDep = Annotated[KnowledgeAdminService, Depends(get_knowledge_admin)]


# --- Агенты -----------------------------------------------------------------


@router.get("/agents", response_model=list[AgentOut])
async def list_agents(admin: AgentsAdmin, agents: AgentAdminDep) -> list[AgentOut]:
    return [to_agent_out(agent) for agent in await agents.list_all()]


@router.post("/agents", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: AgentIn,
    request: Request,
    admin: AgentsAdmin,
    agents: AgentAdminDep,
    audit: AuditDep,
) -> AgentOut:
    """Создаёт нового специализированного агента.

    Агент сразу становится доступен Alex для делегирования — код не меняется.
    """
    agent = await agents.create(payload.model_dump())
    await audit.record(
        AuditAction.agent_created,
        actor_user_id=admin.id,
        target_type="agent",
        target_id=agent.id,
        ip_address=client_ip(request),
        payload={"key": agent.key},
    )
    return to_agent_out(await agents.get(agent.id))


@router.get("/agents/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: UUID, admin: AgentsAdmin, agents: AgentAdminDep) -> AgentOut:
    return to_agent_out(await agents.get(agent_id))


@router.patch("/agents/{agent_id}", response_model=AgentOut)
async def update_agent(
    agent_id: UUID,
    payload: AgentUpdateIn,
    request: Request,
    admin: AgentsAdmin,
    agents: AgentAdminDep,
    audit: AuditDep,
) -> AgentOut:
    """Обновляет агента, включая системного Alex."""
    agent = await agents.update(agent_id, payload.model_dump(exclude_unset=True))
    await audit.record(
        AuditAction.agent_updated,
        actor_user_id=admin.id,
        target_type="agent",
        target_id=agent.id,
        ip_address=client_ip(request),
        payload={"key": agent.key, "fields": sorted(payload.model_dump(exclude_unset=True))},
    )
    return to_agent_out(agent)


@router.delete("/agents/{agent_id}", response_model=OkResponse)
async def delete_agent(
    agent_id: UUID,
    request: Request,
    admin: AgentsAdmin,
    agents: AgentAdminDep,
    audit: AuditDep,
) -> OkResponse:
    """Удаляет агента. Alex защищён от удаления."""
    agent = await agents.get(agent_id)
    key = agent.key
    await agents.delete(agent_id)
    await audit.record(
        AuditAction.agent_deleted,
        actor_user_id=admin.id,
        target_type="agent",
        target_id=agent_id,
        ip_address=client_ip(request),
        payload={"key": key},
    )
    return OkResponse(message="Агент удалён")


@router.post("/agents/{agent_id}/avatar/{variant}", response_model=AgentOut)
async def set_agent_avatar(
    agent_id: UUID,
    variant: AvatarVariant,
    request: Request,
    admin: AgentsAdmin,
    agents: AgentAdminDep,
    avatars: AgentAvatarDep,
    audit: AuditDep,
    upload: UploadFile = File(...),
) -> AgentOut:
    """Загружает аватарку агента: `default` — анфас, `thinking` — за работой."""
    agent = await agents.get(agent_id)
    await avatars.set(
        agent,
        variant,
        uploader=admin,
        data=await upload.read(),
        filename=upload.filename or f"{agent.key}_{variant.value}",
        content_type=upload.content_type or "application/octet-stream",
    )
    await audit.record(
        AuditAction.agent_updated,
        actor_user_id=admin.id,
        target_type="agent",
        target_id=agent.id,
        ip_address=client_ip(request),
        payload={"key": agent.key, "avatar": variant.value},
    )
    return to_agent_out(await agents.get(agent_id))


@router.delete("/agents/{agent_id}/avatar/{variant}", response_model=AgentOut)
async def clear_agent_avatar(
    agent_id: UUID,
    variant: AvatarVariant,
    request: Request,
    admin: AgentsAdmin,
    agents: AgentAdminDep,
    avatars: AgentAvatarDep,
    audit: AuditDep,
) -> AgentOut:
    """Снимает аватарку агента — интерфейс вернётся к инициалам."""
    agent = await agents.get(agent_id)
    await avatars.clear(agent, variant)
    await audit.record(
        AuditAction.agent_updated,
        actor_user_id=admin.id,
        target_type="agent",
        target_id=agent.id,
        ip_address=client_ip(request),
        payload={"key": agent.key, "avatar_cleared": variant.value},
    )
    return to_agent_out(await agents.get(agent_id))


@router.put("/agents/{agent_id}/tools", response_model=AgentOut)
async def set_agent_tools(
    agent_id: UUID, payload: AgentToolsIn, admin: AgentsAdmin, agents: AgentAdminDep
) -> AgentOut:
    """Заменяет набор инструментов агента переданным списком."""
    return to_agent_out(await agents.set_tools(agent_id, payload.tool_ids))


@router.put("/agents/{agent_id}/knowledge", response_model=AgentOut)
async def set_agent_knowledge(
    agent_id: UUID, payload: AgentKnowledgeIn, admin: AgentsAdmin, agents: AgentAdminDep
) -> AgentOut:
    """Заменяет набор баз знаний агента переданным списком."""
    return to_agent_out(await agents.set_knowledge_bases(agent_id, payload.knowledge_base_ids))


# --- Инструменты ------------------------------------------------------------


@router.get("/tools", response_model=list[ToolOut])
async def list_tools(admin: ToolsAdmin, tools: ToolAdminDep) -> list[ToolOut]:
    return [ToolOut.model_validate(tool) for tool in await tools.list_all()]


@router.get("/tools/implementations", response_model=list[str])
async def list_tool_implementations(admin: ToolsAdmin, tools: ToolAdminDep) -> list[str]:
    """Доступные реализации инструментов (для выпадающего списка в UI)."""
    return tools.available_implementations()


@router.post("/tools", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_tool(
    payload: ToolIn,
    request: Request,
    admin: ToolsAdmin,
    tools: ToolAdminDep,
    audit: AuditDep,
) -> ToolOut:
    tool = await tools.create(payload.model_dump())
    await audit.record(
        AuditAction.tool_created,
        actor_user_id=admin.id,
        target_type="tool",
        target_id=tool.id,
        ip_address=client_ip(request),
        payload={"key": tool.key},
    )
    return ToolOut.model_validate(tool)


@router.patch("/tools/{tool_id}", response_model=ToolOut)
async def update_tool(
    tool_id: UUID,
    payload: ToolUpdateIn,
    request: Request,
    admin: ToolsAdmin,
    tools: ToolAdminDep,
    audit: AuditDep,
) -> ToolOut:
    tool = await tools.update(tool_id, payload.model_dump(exclude_unset=True))
    await audit.record(
        AuditAction.tool_updated,
        actor_user_id=admin.id,
        target_type="tool",
        target_id=tool.id,
        ip_address=client_ip(request),
    )
    return ToolOut.model_validate(tool)


@router.delete("/tools/{tool_id}", response_model=OkResponse)
async def delete_tool(
    tool_id: UUID,
    request: Request,
    admin: ToolsAdmin,
    tools: ToolAdminDep,
    audit: AuditDep,
) -> OkResponse:
    await tools.delete(tool_id)
    await audit.record(
        AuditAction.tool_deleted,
        actor_user_id=admin.id,
        target_type="tool",
        target_id=tool_id,
        ip_address=client_ip(request),
    )
    return OkResponse(message="Инструмент удалён")


# --- Модели -----------------------------------------------------------------


def get_model_catalog(settings: SettingsDep, redis: RedisDep) -> OpenRouterCatalog:
    return OpenRouterCatalog(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        redis=redis,
    )


CatalogDep = Annotated[OpenRouterCatalog, Depends(get_model_catalog)]


@router.get("/models", response_model=list[AIModelOut])
async def list_models(admin: ModelsAdmin, models: ModelAdminDep) -> list[AIModelOut]:
    """Модели, подключённые к платформе и доступные для назначения агентам."""
    return [AIModelOut.model_validate(model) for model in await models.list_all()]


@router.get("/models/catalog", response_model=list[CatalogModelOut])
async def model_catalog(
    admin: ModelsAdmin,
    models: ModelAdminDep,
    catalog: CatalogDep,
    query: str | None = Query(default=None, max_length=120),
    refresh: bool = Query(default=False),
) -> list[CatalogModelOut]:
    """Каталог моделей OpenRouter, пригодных для агентов.

    В списке только модели с текстовым входом-выходом и поддержкой вызова
    инструментов: на остальных агент работать не сможет.
    """
    connected = await models.connected_keys()
    needle = (query or "").strip().lower()

    return [
        CatalogModelOut(**item.to_dict(), is_connected=item.model_key in connected)
        for item in await catalog.list_agent_models(refresh=refresh)
        if not needle or needle in item.model_key.lower() or needle in item.display_name.lower()
    ]


@router.post("/models", response_model=AIModelOut, status_code=status.HTTP_201_CREATED)
async def import_model(
    payload: AIModelImportIn,
    request: Request,
    admin: ModelsAdmin,
    models: ModelAdminDep,
    catalog: CatalogDep,
    audit: AuditDep,
) -> AIModelOut:
    """Подключает модель из каталога OpenRouter вместе с её ценами."""
    catalog_model = await catalog.find(payload.model_key)
    if catalog_model is None:
        raise ValidationError(
            "Модель не найдена в каталоге OpenRouter или не подходит для агентов",
            details={"model_key": payload.model_key},
        )

    model = await models.import_from_catalog(catalog_model)
    await audit.record(
        AuditAction.model_imported,
        actor_user_id=admin.id,
        target_type="model",
        target_id=model.id,
        ip_address=client_ip(request),
        payload={"model_key": model.model_key},
    )
    return AIModelOut.model_validate(model)


@router.post("/models/sync", response_model=SyncResultOut)
async def sync_model_prices(
    request: Request,
    admin: ModelsAdmin,
    models: ModelAdminDep,
    catalog: CatalogDep,
    audit: AuditDep,
) -> SyncResultOut:
    """Обновляет цены подключённых моделей по актуальному каталогу."""
    updated = await models.sync_prices(await catalog.list_agent_models(refresh=True))
    await audit.record(
        AuditAction.model_updated,
        actor_user_id=admin.id,
        target_type="model",
        ip_address=client_ip(request),
        payload={"synced": updated},
    )
    return SyncResultOut(updated=updated, message=f"Цены обновлены у {updated} моделей")


@router.patch("/models/{model_id}", response_model=AIModelOut)
async def update_model(
    model_id: UUID,
    payload: AIModelUpdateIn,
    request: Request,
    admin: ModelsAdmin,
    models: ModelAdminDep,
    audit: AuditDep,
) -> AIModelOut:
    model = await models.update(model_id, payload.model_dump(exclude_unset=True))
    await audit.record(
        AuditAction.model_updated,
        actor_user_id=admin.id,
        target_type="model",
        target_id=model.id,
        ip_address=client_ip(request),
    )
    return AIModelOut.model_validate(model)


@router.delete("/models/{model_id}", response_model=OkResponse)
async def delete_model(
    model_id: UUID,
    request: Request,
    admin: ModelsAdmin,
    models: ModelAdminDep,
    audit: AuditDep,
) -> OkResponse:
    await models.delete(model_id)
    await audit.record(
        AuditAction.model_deleted,
        actor_user_id=admin.id,
        target_type="model",
        target_id=model_id,
        ip_address=client_ip(request),
    )
    return OkResponse(message="Модель удалена")


# --- Знания -----------------------------------------------------------------


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseOut])
async def list_knowledge_bases(
    admin: KnowledgeAdmin, knowledge: KnowledgeAdminDep
) -> list[KnowledgeBaseOut]:
    return [KnowledgeBaseOut.model_validate(base) for base in await knowledge.list_bases()]


@router.post(
    "/knowledge-bases", response_model=KnowledgeBaseOut, status_code=status.HTTP_201_CREATED
)
async def create_knowledge_base(
    payload: KnowledgeBaseIn,
    request: Request,
    admin: KnowledgeAdmin,
    knowledge: KnowledgeAdminDep,
    audit: AuditDep,
) -> KnowledgeBaseOut:
    """Создаёт базу знаний. Без `company_id` она глобальная для всей платформы."""
    base = await knowledge.create_base(payload.model_dump())
    await audit.record(
        AuditAction.knowledge_created,
        actor_user_id=admin.id,
        company_id=base.company_id,
        target_type="knowledge_base",
        target_id=base.id,
        ip_address=client_ip(request),
    )
    return KnowledgeBaseOut.model_validate(base)


@router.delete("/knowledge-bases/{base_id}", response_model=OkResponse)
async def delete_knowledge_base(
    base_id: UUID,
    request: Request,
    admin: KnowledgeAdmin,
    knowledge: KnowledgeAdminDep,
    audit: AuditDep,
) -> OkResponse:
    await knowledge.delete_base(base_id)
    await audit.record(
        AuditAction.knowledge_deleted,
        actor_user_id=admin.id,
        target_type="knowledge_base",
        target_id=base_id,
        ip_address=client_ip(request),
    )
    return OkResponse(message="База знаний удалена")


@router.get("/knowledge-bases/{base_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    base_id: UUID, admin: KnowledgeAdmin, knowledge: KnowledgeAdminDep
) -> list[DocumentOut]:
    return [
        DocumentOut.model_validate(document) for document in await knowledge.list_documents(base_id)
    ]


@router.post(
    "/knowledge-bases/{base_id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_document(
    base_id: UUID,
    request: Request,
    admin: KnowledgeAdmin,
    knowledge: KnowledgeAdminDep,
    files: FileServiceDep,
    audit: AuditDep,
    upload: UploadFile = File(...),
    title: str | None = Form(default=None),
) -> DocumentOut:
    """Загружает документ в базу знаний и ставит его в очередь на индексацию.

    Возвращает 202: индексация идёт в фоне, статус документа обновится сам.
    """
    # Отдельной проверки на глобальную базу знаний здесь больше нет: весь
    # раздел закрыт правом «Управление базами знаний», и держатель этого
    # права распоряжается базами платформы наравне с базами компаний.
    base = await knowledge.get_base(base_id)

    data = await upload.read()
    stored = await files.upload(
        # У глобальной базы знаний компании-владельца нет: файл принадлежит
        # платформе. Подставлять сюда id администратора нельзя — это чужой
        # тип идентификатора, и запись падала на внешнем ключе компании.
        company_id=base.company_id,
        project_id=None,
        uploader=admin,
        data=data,
        filename=upload.filename or "document",
        content_type=upload.content_type or "application/octet-stream",
        # Только файлы этого назначения потом предлагаются другим базам знаний.
        purpose=FilePurpose.knowledge_document,
    )
    document = await knowledge.create_document(
        knowledge_base_id=base_id,
        company_id=base.company_id,
        file_id=stored.id,
        title=title or stored.filename,
        checksum=stored.checksum,
    )
    await enqueue_document_ingestion(document.id)

    await audit.record(
        AuditAction.document_uploaded,
        actor_user_id=admin.id,
        company_id=base.company_id,
        target_type="document",
        target_id=document.id,
        ip_address=client_ip(request),
        payload={"title": document.title},
    )
    return DocumentOut.model_validate(document)


@router.get("/knowledge-bases/{base_id}/available-files", response_model=list[StoredFileOut])
async def list_reusable_files(
    base_id: UUID, admin: KnowledgeAdmin, knowledge: KnowledgeAdminDep
) -> list[StoredFileOut]:
    """Ранее загруженные файлы, которые можно подключить к этой базе знаний.

    Уже подключённые к базе файлы помечены — повторно добавить их нельзя.
    """
    base = await knowledge.get_base(base_id)
    attached = {
        document.file_id for document in await knowledge.list_documents(base_id) if document.file_id
    }
    return [
        StoredFileOut(
            id=stored.id,
            filename=stored.filename,
            content_type=stored.content_type,
            size_bytes=stored.size_bytes,
            created_at=stored.created_at,
            is_attached=stored.id in attached,
        )
        for stored in await knowledge.reusable_files(company_id=base.company_id)
    ]


@router.post(
    "/knowledge-bases/{base_id}/documents/from-file",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def attach_existing_document(
    base_id: UUID,
    payload: DocumentFromFileIn,
    request: Request,
    admin: KnowledgeAdmin,
    knowledge: KnowledgeAdminDep,
    audit: AuditDep,
) -> DocumentOut:
    """Подключает к базе знаний уже загруженный файл — без повторной загрузки."""
    document = await knowledge.attach_existing_file(
        knowledge_base_id=base_id, file_id=payload.file_id, title=payload.title
    )
    await enqueue_document_ingestion(document.id)

    await audit.record(
        AuditAction.document_uploaded,
        actor_user_id=admin.id,
        company_id=document.company_id,
        target_type="document",
        target_id=document.id,
        ip_address=client_ip(request),
        payload={"title": document.title, "reused_file_id": str(payload.file_id)},
    )
    return DocumentOut.model_validate(document)


@router.delete("/documents/{document_id}", response_model=OkResponse)
async def delete_document(
    document_id: UUID,
    request: Request,
    admin: KnowledgeAdmin,
    knowledge: KnowledgeAdminDep,
    audit: AuditDep,
) -> OkResponse:
    await knowledge.delete_document(document_id)
    await audit.record(
        AuditAction.document_deleted,
        actor_user_id=admin.id,
        target_type="document",
        target_id=document_id,
        ip_address=client_ip(request),
    )
    return OkResponse(message="Документ удалён")


@router.post("/documents/{document_id}/reindex", response_model=OkResponse)
async def reindex_document(document_id: UUID, admin: KnowledgeAdmin) -> OkResponse:
    """Повторно индексирует документ (после смены параметров базы знаний)."""
    await enqueue_document_ingestion(document_id)
    return OkResponse(message="Переиндексация запущена")


# --- Роли и права -----------------------------------------------------------


@router.get("/permissions", response_model=list[PermissionOut])
async def list_permissions(admin: AdminUser) -> list[PermissionOut]:
    """Полный список прав с подписями для формы роли.

    Доступен любому администратору: без него нельзя показать, какие права
    выданы пользователю, — а собрать роль всё равно может только держатель
    права «Управление ролями».
    """
    return [
        PermissionOut(
            key=permission.value,
            label=PERMISSION_LABELS[permission],
            description=PERMISSION_DESCRIPTIONS[permission],
        )
        for permission in Permission
    ]


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(admin: AdminUser, roles: RoleServiceDep) -> list[RoleOut]:
    """Роли платформы вместе с числом держателей."""
    counts = await roles.user_counts()
    return [_to_role_out(role, counts.get(role.id, 0)) for role in await roles.list_all()]


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleIn,
    request: Request,
    admin: RolesAdmin,
    roles: RoleServiceDep,
    audit: AuditDep,
) -> RoleOut:
    """Создаёт роль из набора прав."""
    role = await roles.create(payload.model_dump())
    await audit.record(
        AuditAction.role_created,
        actor_user_id=admin.id,
        target_type="role",
        target_id=role.id,
        ip_address=client_ip(request),
        payload={"key": role.key, "permissions": role.permissions},
    )
    return _to_role_out(role, 0)


@router.patch("/roles/{role_id}", response_model=RoleOut)
async def update_role(
    role_id: UUID,
    payload: RoleUpdateIn,
    request: Request,
    admin: RolesAdmin,
    roles: RoleServiceDep,
    audit: AuditDep,
) -> RoleOut:
    """Обновляет роль. Системная роль защищена от изменений."""
    role = await roles.update(role_id, payload.model_dump(exclude_unset=True))
    counts = await roles.user_counts()
    await audit.record(
        AuditAction.role_updated,
        actor_user_id=admin.id,
        target_type="role",
        target_id=role.id,
        ip_address=client_ip(request),
        payload={"key": role.key, "permissions": role.permissions},
    )
    return _to_role_out(role, counts.get(role.id, 0))


@router.delete("/roles/{role_id}", response_model=OkResponse)
async def delete_role(
    role_id: UUID,
    request: Request,
    admin: RolesAdmin,
    roles: RoleServiceDep,
    audit: AuditDep,
) -> OkResponse:
    """Удаляет роль. Пользователи теряют выданные ею права."""
    role = await roles.get(role_id)
    key = role.key
    await roles.delete(role_id)
    await audit.record(
        AuditAction.role_deleted,
        actor_user_id=admin.id,
        target_type="role",
        target_id=role_id,
        ip_address=client_ip(request),
        payload={"key": key},
    )
    return OkResponse(message="Роль удалена")


# --- Пользователи -----------------------------------------------------------


@router.get("/users", response_model=AdminUserPage)
async def list_users(
    admin: UserDirectoryReader,
    users: UserAdminDep,
    query: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AdminUserPage:
    """Пользователи платформы: роли и остаток личного баланса."""
    rows, total = await users.list_users(query=query, limit=limit, offset=offset)
    return AdminUserPage(
        items=[_to_user_out(row) for row in rows],
        total=total,
        has_more=offset + len(rows) < total,
    )


@router.put("/users/{user_id}/roles", response_model=AdminUserOut)
async def set_user_roles(
    user_id: UUID,
    payload: UserRolesIn,
    request: Request,
    admin: UsersAdmin,
    users: UserAdminDep,
    audit: AuditDep,
) -> AdminUserOut:
    """Заменяет набор ролей пользователя переданным списком.

    Роли открывают доступ к админ-панели: пользователь увидит ровно те
    разделы, которые покрыты правами выданных ролей.
    """
    roles = await users.set_roles(user_id, payload.role_ids, granted_by=admin.id)
    await audit.record(
        AuditAction.user_roles_changed,
        actor_user_id=admin.id,
        target_type="user",
        target_id=user_id,
        ip_address=client_ip(request),
        payload={"roles": [role.key for role in roles]},
    )
    return _to_user_out(await users.row(user_id))


@router.patch("/users/{user_id}/active", response_model=AdminUserOut)
async def set_user_active(
    user_id: UUID,
    payload: UserActiveIn,
    request: Request,
    admin: UsersAdmin,
    users: UserAdminDep,
    audit: AuditDep,
) -> AdminUserOut:
    """Включает или отключает учётную запись пользователя."""
    await users.set_active(user_id, is_active=payload.is_active, actor_id=admin.id)
    await audit.record(
        AuditAction.user_active_changed,
        actor_user_id=admin.id,
        target_type="user",
        target_id=user_id,
        ip_address=client_ip(request),
        payload={"is_active": payload.is_active},
    )
    return _to_user_out(await users.row(user_id))


# --- Балансы пользователей --------------------------------------------------


@router.get("/users/{user_id}/balance", response_model=UserBalanceOut)
async def user_balance(user_id: UUID, admin: BillingAdmin, users: UserAdminDep) -> UserBalanceOut:
    """Личный баланс пользователя и журнал движений по нему."""
    row = await users.row(user_id)
    return UserBalanceOut(
        user_id=row.user.id,
        email=row.user.email,
        amount_rub=round(float(row.balance_rub), 2),
        entries=[
            PersonalBalanceEntryOut.model_validate(entry)
            for entry in await users.balance_entries(user_id)
        ],
    )


@router.post("/users/{user_id}/balance/topup", response_model=UserBalanceOut)
async def top_up_user_balance(
    user_id: UUID,
    payload: BalanceTopUpIn,
    request: Request,
    admin: BillingAdmin,
    users: UserAdminDep,
    audit: AuditDep,
) -> UserBalanceOut:
    """Пополняет личный баланс пользователя.

    Деньги попадают на личный баланс, откуда пользователь переводит их на
    баланс своей компании: работу агентов оплачивает компания, а не человек.
    """
    amount = await users.top_up_balance(
        user_id, payload.amount_rub, description=payload.description or ""
    )
    await audit.record(
        AuditAction.user_balance_credited,
        actor_user_id=admin.id,
        target_type="user",
        target_id=user_id,
        ip_address=client_ip(request),
        payload={"amount_rub": float(payload.amount_rub), "balance_rub": float(amount)},
    )
    return await user_balance(user_id, admin, users)


# --- Мониторинг -------------------------------------------------------------


@router.get("/stats", response_model=PlatformStatsOut)
async def platform_stats(admin: AuditViewer, session: DBDep) -> PlatformStatsOut:
    """Сводка по платформе для дашборда администратора."""
    from datetime import UTC, datetime, timedelta

    since = datetime.now(UTC) - timedelta(days=30)

    async def count(model, *conditions) -> int:
        return int(await session.scalar(select(func.count(model.id)).where(*conditions)) or 0)

    cost = await session.scalar(
        select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(
            UsageRecord.created_at >= since
        )
    )
    return PlatformStatsOut(
        users=await count(User),
        companies=await count(Company),
        projects=await count(Project),
        runs_last_30d=await count(Run, Run.created_at >= since),
        cost_last_30d_usd=round(float(cost or 0.0), 4),
        active_agents=await count(Agent, Agent.is_active.is_(True)),
        active_tools=await count(Tool, Tool.is_active.is_(True)),
    )


@router.get("/audit", response_model=AuditPage)
async def platform_audit(
    admin: AuditViewer,
    audit: AuditDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None, max_length=120),
) -> AuditPage:
    """Страница журнала аудита с общим количеством записей."""
    entries, total = await audit.list_platform(limit=limit, offset=offset, action=action)
    return AuditPage(
        items=[AuditLogOut.model_validate(entry) for entry in entries],
        total=total,
        has_more=offset + len(entries) < total,
    )
