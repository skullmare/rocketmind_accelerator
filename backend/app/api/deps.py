"""Зависимости FastAPI: сессия БД, текущий пользователь, сервисы, лимиты.

Слой намеренно тонкий: он собирает объекты и передаёт их в сервисы.
Никакой бизнес-логики здесь нет.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.events.bus import EventBus
from app.billing.balance import BalanceService
from app.billing.payments import PaymentService
from app.billing.transfers import TransferService
from app.billing.usage import UsageService
from app.billing.user_balance import UserBalanceService
from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError
from app.core.permissions import Permission
from app.core.rate_limit import RateLimiter
from app.core.redis import get_redis
from app.db.models import CompanyRole, Project, Run, StoredFile, User
from app.db.session import get_session_factory
from app.services.access import AccessService, CompanyAccess
from app.services.agent_avatar_service import AgentAvatarService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.company_service import CompanyService, UserProfileService
from app.services.conversation_service import ConversationService
from app.services.document_service import DocumentService
from app.services.email_service import EmailService, create_email_backend
from app.services.file_service import FileService
from app.services.project_service import ProjectService
from app.services.role_service import RoleService
from app.services.run_recovery import RunRecoveryService
from app.services.user_admin_service import UserAdminService
from app.storage.s3 import S3Storage

ACCESS_COOKIE = "raccel_access"
REFRESH_COOKIE = "raccel_refresh"


async def get_db() -> AsyncIterator[AsyncSession]:
    """Сессия БД на время запроса с автоматическим commit/rollback."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


SettingsDep = Annotated[Settings, Depends(get_settings)]
DBDep = Annotated[AsyncSession, Depends(get_db)]


def get_redis_client() -> Redis:
    return get_redis()


RedisDep = Annotated[Redis, Depends(get_redis_client)]


def get_storage(settings: SettingsDep) -> S3Storage:
    return S3Storage(settings)


StorageDep = Annotated[S3Storage, Depends(get_storage)]


# --- Сервисы ----------------------------------------------------------------


def get_email_service(settings: SettingsDep) -> EmailService:
    return EmailService(create_email_backend(settings), settings)


def get_auth_service(
    session: DBDep,
    settings: SettingsDep,
    email: Annotated[EmailService, Depends(get_email_service)],
) -> AuthService:
    return AuthService(session, settings, email)


def get_access_service(session: DBDep) -> AccessService:
    return AccessService(session)


def get_audit_service(session: DBDep) -> AuditService:
    return AuditService(session)


def get_usage_service(session: DBDep, settings: SettingsDep) -> UsageService:
    return UsageService(session, settings)


def get_balance_service(session: DBDep) -> BalanceService:
    return BalanceService(session)


def get_payment_service(session: DBDep, settings: SettingsDep) -> PaymentService:
    return PaymentService(session, settings)


def get_user_balance_service(session: DBDep) -> UserBalanceService:
    return UserBalanceService(session)


def get_transfer_service(session: DBDep) -> TransferService:
    return TransferService(session)


def get_company_service(
    session: DBDep,
    access: Annotated[AccessService, Depends(get_access_service)],
    storage: StorageDep,
) -> CompanyService:
    return CompanyService(session, access, storage)


def get_profile_service(session: DBDep) -> UserProfileService:
    return UserProfileService(session)


def get_project_service(session: DBDep) -> ProjectService:
    return ProjectService(session)


def get_run_recovery(session: DBDep, redis: RedisDep) -> RunRecoveryService:
    return RunRecoveryService(session, redis)


RunRecoveryDep = Annotated[RunRecoveryService, Depends(get_run_recovery)]


def get_conversation_service(
    session: DBDep,
    usage: Annotated[UsageService, Depends(get_usage_service)],
    recovery: RunRecoveryDep,
) -> ConversationService:
    return ConversationService(session, usage, recovery)


def get_file_service(session: DBDep, storage: StorageDep, settings: SettingsDep) -> FileService:
    return FileService(session, storage, settings)


def get_document_service(
    session: DBDep, storage: StorageDep, settings: SettingsDep
) -> DocumentService:
    return DocumentService(session, storage, settings)


def get_agent_avatar_service(
    session: DBDep,
    files: Annotated[FileService, Depends(get_file_service)],
    settings: SettingsDep,
) -> AgentAvatarService:
    return AgentAvatarService(session, files, settings)


def get_role_service(session: DBDep) -> RoleService:
    return RoleService(session)


def get_user_admin_service(
    session: DBDep,
    roles: Annotated[RoleService, Depends(get_role_service)],
    balances: Annotated[UserBalanceService, Depends(get_user_balance_service)],
) -> UserAdminService:
    return UserAdminService(session, roles, balances)


def get_event_bus(redis: RedisDep) -> EventBus:
    return EventBus(redis)


def get_rate_limiter(settings: SettingsDep) -> RateLimiter:
    return RateLimiter(enabled=settings.rate_limit_enabled)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
AccessDep = Annotated[AccessService, Depends(get_access_service)]
AuditDep = Annotated[AuditService, Depends(get_audit_service)]
UsageDep = Annotated[UsageService, Depends(get_usage_service)]
BalanceDep = Annotated[BalanceService, Depends(get_balance_service)]
UserBalanceDep = Annotated[UserBalanceService, Depends(get_user_balance_service)]
TransferDep = Annotated[TransferService, Depends(get_transfer_service)]
PaymentDep = Annotated[PaymentService, Depends(get_payment_service)]
CompanyServiceDep = Annotated[CompanyService, Depends(get_company_service)]
ProfileServiceDep = Annotated[UserProfileService, Depends(get_profile_service)]
ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]
ConversationServiceDep = Annotated[ConversationService, Depends(get_conversation_service)]
FileServiceDep = Annotated[FileService, Depends(get_file_service)]
DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]
AgentAvatarDep = Annotated[AgentAvatarService, Depends(get_agent_avatar_service)]
RoleServiceDep = Annotated[RoleService, Depends(get_role_service)]
UserAdminDep = Annotated[UserAdminService, Depends(get_user_admin_service)]
EventBusDep = Annotated[EventBus, Depends(get_event_bus)]
RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


# --- Аутентификация ---------------------------------------------------------


def extract_access_token(request: Request) -> str:
    """Достаёт access-токен из httpOnly-куки или заголовка Authorization.

    Кука — основной способ для браузера (недоступна из JS, значит XSS не даёт
    угнать токен). Заголовок оставлен для интеграций и отладки.
    """
    if token := request.cookies.get(ACCESS_COOKIE):
        return token

    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()

    raise AuthenticationError("Требуется аутентификация")


async def get_current_user(request: Request, auth: AuthServiceDep) -> User:
    """Текущий пользователь по access-токену."""
    return await auth.authenticate(extract_access_token(request))


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: Permission) -> Callable[..., Awaitable[User]]:
    """Строит зависимость, требующую конкретное право администрирования.

    Право проверяется по ролям пользователя (`app/services/access.py`).
    Один маршрут — одно право: так список разделов в интерфейсе и список
    доступных маршрутов задаются одним и тем же перечислением.
    """

    async def dependency(user: CurrentUser, access: AccessDep) -> User:
        await access.require_permission(user, permission)
        return user

    return dependency


def require_any_of(*permissions: Permission) -> Callable[..., Awaitable[User]]:
    """Строит зависимость, требующую хотя бы одно из перечисленных прав."""

    async def dependency(user: CurrentUser, access: AccessDep) -> User:
        await access.require_any_of(user, *permissions)
        return user

    return dependency


async def get_admin_user(user: CurrentUser, access: AccessDep) -> User:
    """Требует хотя бы одно право администрирования — вход в админ-панель."""
    await access.require_any_permission(user)
    return user


AdminUser = Annotated[User, Depends(get_admin_user)]
AgentsAdmin = Annotated[User, Depends(require_permission(Permission.agents_manage))]
ToolsAdmin = Annotated[User, Depends(require_permission(Permission.tools_manage))]
ModelsAdmin = Annotated[User, Depends(require_permission(Permission.models_manage))]
KnowledgeAdmin = Annotated[User, Depends(require_permission(Permission.knowledge_manage))]
RolesAdmin = Annotated[User, Depends(require_permission(Permission.roles_manage))]
UsersAdmin = Annotated[User, Depends(require_permission(Permission.users_manage))]
BillingAdmin = Annotated[User, Depends(require_permission(Permission.billing_manage))]
AuditViewer = Annotated[User, Depends(require_permission(Permission.audit_view))]
#: Список пользователей нужен обоим разделам: и «Пользователи», и «Балансы».
UserDirectoryReader = Annotated[
    User, Depends(require_any_of(Permission.users_manage, Permission.billing_manage))
]


# --- Доступ к ресурсам ------------------------------------------------------


async def get_company_access(
    company_id: UUID, user: CurrentUser, access: AccessDep
) -> CompanyAccess:
    """Проверяет доступ к компании из пути запроса."""
    return await access.company_access(user, company_id)


CompanyAccessDep = Annotated[CompanyAccess, Depends(get_company_access)]


async def get_project_read(
    project_id: UUID, user: CurrentUser, access: AccessDep
) -> tuple[Project, CompanyAccess]:
    return await access.project_access(user, project_id)


async def get_project_write(
    project_id: UUID, user: CurrentUser, access: AccessDep
) -> tuple[Project, CompanyAccess]:
    return await access.project_access(user, project_id, minimum=CompanyRole.member)


ProjectRead = Annotated[tuple[Project, CompanyAccess], Depends(get_project_read)]
ProjectWrite = Annotated[tuple[Project, CompanyAccess], Depends(get_project_write)]


async def get_run_read(
    run_id: UUID, user: CurrentUser, access: AccessDep
) -> tuple[Run, CompanyAccess]:
    return await access.run_access(user, run_id)


RunRead = Annotated[tuple[Run, CompanyAccess], Depends(get_run_read)]


async def get_file_read(
    file_id: UUID, user: CurrentUser, access: AccessDep
) -> tuple[StoredFile, CompanyAccess]:
    return await access.file_access(user, file_id)


FileRead = Annotated[tuple[StoredFile, CompanyAccess], Depends(get_file_read)]


# --- Прочее -----------------------------------------------------------------


def client_ip(request: Request) -> str:
    """IP клиента с учётом обратного прокси."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")[:512]
