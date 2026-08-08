"""Маршруты аутентификации.

Токены передаются httpOnly-куками: JS их не читает, поэтому XSS не приводит
к угону сессии. Для защиты от CSRF используется `SameSite=Lax` плюс то, что
все изменяющие операции требуют JSON-тела и заголовка Content-Type.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from app.api.deps import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    AuditDep,
    AuthServiceDep,
    CurrentUser,
    ProfileServiceDep,
    RateLimiterDep,
    SettingsDep,
    client_ip,
    user_agent,
)
from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.schemas.auth import (
    RequestCodeIn,
    SessionOut,
    UpdateProfileIn,
    UserOut,
    VerifyCodeIn,
)
from app.schemas.common import OkResponse
from app.services.audit_service import AuditAction
from app.services.auth_service import TokenPair

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, tokens: TokenPair, settings: Settings) -> None:
    """Устанавливает куки доступа. Пути разные: refresh нужен только на /auth."""
    common = {
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": "lax",
        "domain": settings.cookie_domain or None,
    }
    response.set_cookie(
        ACCESS_COOKIE,
        tokens.access_token,
        max_age=settings.access_token_ttl_minutes * 60,
        path="/",
        **common,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=f"{settings.api_prefix}/auth",
        **common,
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/", domain=settings.cookie_domain or None)
    response.delete_cookie(
        REFRESH_COOKIE,
        path=f"{settings.api_prefix}/auth",
        domain=settings.cookie_domain or None,
    )


@router.post("/request-code", response_model=OkResponse)
async def request_code(
    payload: RequestCodeIn,
    request: Request,
    auth: AuthServiceDep,
    audit: AuditDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
) -> OkResponse:
    """Отправляет одноразовый код на email.

    Ответ одинаков независимо от того, зарегистрирован адрес или нет:
    иначе endpoint превратился бы в способ проверять существование аккаунтов.
    """
    ip = client_ip(request)
    await limiter.enforce(f"auth:ip:{ip}", settings.rate_limit_auth)
    await limiter.enforce(f"auth:email:{payload.email.lower()}", settings.rate_limit_auth)

    await auth.request_code(payload.email, ip_address=ip)
    await audit.record(
        AuditAction.login_requested,
        ip_address=ip,
        payload={"email_domain": payload.email.split("@")[-1]},
    )
    return OkResponse(message="Если адрес корректен, код отправлен на почту")


@router.post("/verify-code", response_model=SessionOut)
async def verify_code(
    payload: VerifyCodeIn,
    request: Request,
    response: Response,
    auth: AuthServiceDep,
    audit: AuditDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
) -> SessionOut:
    """Проверяет код и открывает сессию."""
    ip = client_ip(request)
    await limiter.enforce(f"verify:ip:{ip}", settings.rate_limit_auth)

    try:
        user, tokens, is_new = await auth.verify_code(
            payload.email, payload.code, user_agent=user_agent(request), ip_address=ip
        )
    except AuthenticationError:
        await audit.record(
            AuditAction.login_failed,
            ip_address=ip,
            payload={"email_domain": payload.email.split("@")[-1]},
        )
        raise

    _set_auth_cookies(response, tokens, settings)
    await audit.record(
        AuditAction.login_succeeded,
        actor_user_id=user.id,
        ip_address=ip,
        user_agent=user_agent(request),
    )
    return SessionOut(user=UserOut.model_validate(user), is_new_user=is_new)


@router.post("/refresh", response_model=SessionOut)
async def refresh(
    request: Request, response: Response, auth: AuthServiceDep, settings: SettingsDep
) -> SessionOut:
    """Обновляет пару токенов по refresh-куке."""
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise AuthenticationError("Сессия не найдена")

    user, tokens = await auth.refresh(
        token, user_agent=user_agent(request), ip_address=client_ip(request)
    )
    _set_auth_cookies(response, tokens, settings)
    return SessionOut(user=UserOut.model_validate(user))


@router.post("/logout", response_model=OkResponse)
async def logout(
    request: Request,
    response: Response,
    user: CurrentUser,
    auth: AuthServiceDep,
    audit: AuditDep,
    settings: SettingsDep,
) -> OkResponse:
    """Завершает текущую сессию."""
    from uuid import UUID

    from app.core.security import TokenType, decode_token

    token = request.cookies.get(ACCESS_COOKIE)
    if token:
        payload = decode_token(settings, token, expected=TokenType.access)
        await auth.logout(UUID(payload.session_id))

    _clear_auth_cookies(response, settings)
    await audit.record(AuditAction.logout, actor_user_id=user.id, ip_address=client_ip(request))
    return OkResponse(message="Сессия завершена")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    """Профиль текущего пользователя."""
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    payload: UpdateProfileIn, user: CurrentUser, profiles: ProfileServiceDep
) -> UserOut:
    """Обновляет профиль: имя, рассказ о себе, язык."""
    updated = await profiles.update_profile(
        user, full_name=payload.full_name, about=payload.about, locale=payload.locale
    )
    return UserOut.model_validate(updated)


@router.post("/me/complete-onboarding", response_model=UserOut, status_code=status.HTTP_200_OK)
async def complete_onboarding(user: CurrentUser, profiles: ProfileServiceDep) -> UserOut:
    """Отмечает онбординг завершённым."""
    return UserOut.model_validate(await profiles.complete_onboarding(user))


@router.post("/sessions/revoke-all", response_model=OkResponse)
async def revoke_all(
    response: Response, user: CurrentUser, auth: AuthServiceDep, settings: SettingsDep
) -> OkResponse:
    """Завершает все сессии пользователя на всех устройствах."""
    await auth.revoke_all_sessions(user.id)
    _clear_auth_cookies(response, settings)
    return OkResponse(message="Все сессии завершены")
