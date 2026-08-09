"""Аутентификация по одноразовому коду на email.

Почему passwordless: паролей нет — значит, нечего утечь, нечего подобрать и
нечего переиспользовать с других сайтов. Требование заказчика («регистрация по
коду на email») совпадает с более безопасной схемой.

Меры защиты:
  * в БД хранится только argon2-хеш кода;
  * код одноразовый и живёт ограниченное время;
  * ограничено число попыток ввода;
  * ответ на запрос кода одинаков для существующего и несуществующего адреса
    (не раскрываем, кто зарегистрирован);
  * refresh-токены ротируются, сессию можно отозвать.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthenticationError, ValidationError
from app.core.logging import get_logger
from app.core.security import (
    TokenType,
    create_token,
    decode_token,
    generate_otp_code,
    hash_secret,
    verify_secret,
)
from app.db.models import AuthCode, OtpPurpose, User, UserSession
from app.services.email_service import EmailService
from app.services.role_service import RoleService

log = get_logger(__name__)

MAX_ACTIVE_CODES_PER_EMAIL = 3


class TokenPair:
    """Пара токенов, выдаваемая после успешного входа."""

    __slots__ = ("access_token", "refresh_token", "session_id")

    def __init__(self, access_token: str, refresh_token: str, session_id: UUID) -> None:
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.session_id = session_id


class AuthService:
    """Вход по коду, выпуск и обновление токенов."""

    def __init__(
        self, session: AsyncSession, settings: Settings, email_service: EmailService
    ) -> None:
        self._session = session
        self._settings = settings
        self._email = email_service

    # --- Запрос кода --------------------------------------------------------

    async def request_code(self, email: str, *, ip_address: str | None = None) -> None:
        """Создаёт одноразовый код и отправляет его на email."""
        normalized = self._normalize_email(email)
        await self._invalidate_active_codes(normalized)

        code = generate_otp_code()
        self._session.add(
            AuthCode(
                email=normalized,
                code_hash=hash_secret(code),
                purpose=OtpPurpose.login,
                expires_at=datetime.now(UTC) + timedelta(seconds=self._settings.otp_ttl_seconds),
                request_ip=ip_address,
            )
        )
        await self._session.flush()
        await self._email.send_login_code(normalized, code)
        log.info("auth_code_requested", email_domain=normalized.split("@")[-1])

    async def _invalidate_active_codes(self, email: str) -> None:
        """Гасит предыдущие коды: активным остаётся только последний."""
        await self._session.execute(
            update(AuthCode)
            .where(AuthCode.email == email, AuthCode.consumed_at.is_(None))
            .values(consumed_at=datetime.now(UTC))
        )

    # --- Подтверждение кода -------------------------------------------------

    async def verify_code(
        self,
        email: str,
        code: str,
        *,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> tuple[User, TokenPair, bool]:
        """Проверяет код, создаёт пользователя при первом входе, выдаёт токены.

        Возвращает (пользователь, токены, признак первой регистрации).
        """
        normalized = self._normalize_email(email)
        record = await self._find_active_code(normalized)

        if record is None:
            raise AuthenticationError("Код не найден или истёк. Запросите новый.")
        if record.attempts >= self._settings.otp_max_attempts:
            record.consumed_at = datetime.now(UTC)
            await self._session.flush()
            raise AuthenticationError("Превышено число попыток. Запросите новый код.")

        record.attempts += 1
        if not verify_secret(record.code_hash, code.strip()):
            await self._session.flush()
            raise AuthenticationError("Неверный код")

        record.consumed_at = datetime.now(UTC)
        user, is_new = await self._get_or_create_user(normalized)
        if not user.is_active:
            raise AuthenticationError("Учётная запись отключена")

        user.last_login_at = datetime.now(UTC)
        tokens = await self._issue_tokens(user, user_agent=user_agent, ip_address=ip_address)
        await self._session.flush()
        return user, tokens, is_new

    async def _find_active_code(self, email: str) -> AuthCode | None:
        result = await self._session.execute(
            select(AuthCode)
            .where(
                AuthCode.email == email,
                AuthCode.consumed_at.is_(None),
                AuthCode.expires_at > datetime.now(UTC),
            )
            .order_by(desc(AuthCode.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _get_or_create_user(self, email: str) -> tuple[User, bool]:
        result = await self._session.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if user is not None:
            return user, False

        user = User(email=email)
        self._session.add(user)
        await self._session.flush()

        if await self._is_first_administrator(email):
            await RoleService(self._session).grant_system_role(user)

        log.info("user_registered", user_id=str(user.id))
        return user, True

    async def _is_first_administrator(self, email: str) -> bool:
        """Должен ли этот пользователь получить системную роль.

        Роль системного администратора выдаётся при инициализации системы:
        либо тому, чей адрес указан в `BOOTSTRAP_ADMIN_EMAIL`, либо самому
        первому зарегистрировавшемуся, если такой адрес не настроен.

        Проверка «пользователь в системе один» намеренно строже, чем
        «администраторов пока нет»: иначе администратор, снявший с себя
        роль, невольно раздал бы её следующему зарегистрировавшемуся.
        """
        if email == self._settings.bootstrap_admin_email.strip().lower():
            return True

        total = await self._session.scalar(select(func.count(User.id)))
        return int(total or 0) <= 1

    # --- Токены -------------------------------------------------------------

    async def _issue_tokens(
        self, user: User, *, user_agent: str | None, ip_address: str | None
    ) -> TokenPair:
        """Создаёт сессию и пару токенов."""
        session_id = uuid4()
        refresh_token = create_token(
            self._settings,
            subject=str(user.id),
            token_type=TokenType.refresh,
            session_id=str(session_id),
        )
        access_token = create_token(
            self._settings,
            subject=str(user.id),
            token_type=TokenType.access,
            session_id=str(session_id),
            extra_claims={"adm": user.is_platform_admin},
        )

        self._session.add(
            UserSession(
                id=session_id,
                user_id=user.id,
                refresh_token_hash=hash_secret(refresh_token),
                user_agent=(user_agent or "")[:512] or None,
                ip_address=ip_address,
                expires_at=datetime.now(UTC)
                + timedelta(days=self._settings.refresh_token_ttl_days),
            )
        )
        await self._session.flush()
        return TokenPair(access_token, refresh_token, session_id)

    async def refresh(
        self, refresh_token: str, *, user_agent: str | None = None, ip_address: str | None = None
    ) -> tuple[User, TokenPair]:
        """Обновляет пару токенов с ротацией refresh-токена.

        Старая сессия отзывается, выдаётся новая: перехваченный refresh-токен
        перестаёт работать после первого легитимного обновления.
        """
        payload = decode_token(self._settings, refresh_token, expected=TokenType.refresh)
        session = await self._session.get(UserSession, UUID(payload.session_id))

        if session is None or session.revoked_at is not None:
            raise AuthenticationError("Сессия недействительна")
        if session.expires_at <= datetime.now(UTC):
            raise AuthenticationError("Срок действия сессии истёк")
        if not verify_secret(session.refresh_token_hash, refresh_token):
            # Токен не соответствует сессии — возможна кража. Отзываем всё.
            await self.revoke_all_sessions(session.user_id)
            log.warning("refresh_token_mismatch", user_id=str(session.user_id))
            raise AuthenticationError("Сессия недействительна")

        user = await self._session.get(User, session.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Учётная запись недоступна")

        session.revoked_at = datetime.now(UTC)
        tokens = await self._issue_tokens(user, user_agent=user_agent, ip_address=ip_address)
        return user, tokens

    async def logout(self, session_id: UUID) -> None:
        session = await self._session.get(UserSession, session_id)
        if session is not None and session.revoked_at is None:
            session.revoked_at = datetime.now(UTC)
            await self._session.flush()

    async def revoke_all_sessions(self, user_id: UUID) -> None:
        """Отзывает все сессии пользователя (смена устройства, инцидент)."""
        await self._session.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await self._session.flush()

    async def authenticate(self, access_token: str) -> User:
        """Проверяет access-токен и возвращает пользователя."""
        payload = decode_token(self._settings, access_token, expected=TokenType.access)
        user = await self._session.get(User, UUID(payload.subject))
        if user is None or not user.is_active:
            raise AuthenticationError("Пользователь недоступен")

        session = await self._session.get(UserSession, UUID(payload.session_id))
        if session is None or session.revoked_at is not None:
            raise AuthenticationError("Сессия завершена")
        return user

    @staticmethod
    def _normalize_email(email: str) -> str:
        normalized = email.strip().lower()
        if "@" not in normalized or len(normalized) > 320:
            raise ValidationError("Некорректный адрес электронной почты")
        return normalized
