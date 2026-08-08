"""Криптографические примитивы: JWT, хеширование, шифрование секретов.

Модуль намеренно не знает ни про БД, ни про HTTP — только чистые операции.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings
from app.core.errors import AuthenticationError

_hasher = PasswordHasher()


class TokenType(StrEnum):
    access = "access"
    refresh = "refresh"


@dataclass(frozen=True, slots=True)
class TokenPayload:
    """Разобранное содержимое JWT."""

    subject: str
    token_type: TokenType
    session_id: str
    expires_at: datetime
    raw: dict[str, Any]


def hash_secret(value: str) -> str:
    """Хеширует секрет (OTP-код, API-ключ) для хранения в БД."""
    return _hasher.hash(value)


def verify_secret(hashed: str, value: str) -> bool:
    """Сравнивает секрет с хешем в постоянном времени."""
    try:
        return _hasher.verify(hashed, value)
    except (VerifyMismatchError, Exception):  # noqa: BLE001 - любая ошибка = не совпало
        return False


def generate_otp_code(length: int = 6) -> str:
    """Генерирует числовой код подтверждения криптостойким генератором."""
    return "".join(secrets.choice("0123456789") for _ in range(length))


def generate_api_key() -> tuple[str, str, str]:
    """Возвращает (полный ключ, префикс для показа, хеш для хранения)."""
    raw = secrets.token_urlsafe(32)
    key = f"rak_{raw}"
    return key, key[:12], hash_secret(key)


def fingerprint(value: str) -> str:
    """Необратимый короткий отпечаток — для логов и dedup без утечки значения."""
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left, right)


def create_token(
    settings: Settings,
    *,
    subject: str,
    token_type: TokenType,
    session_id: str,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Выпускает подписанный JWT нужного типа."""
    now = datetime.now(UTC)
    ttl = (
        timedelta(minutes=settings.access_token_ttl_minutes)
        if token_type is TokenType.access
        else timedelta(days=settings.refresh_token_ttl_days)
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type.value,
        "sid": session_id,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": secrets.token_urlsafe(16),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(settings: Settings, token: str, *, expected: TokenType) -> TokenPayload:
    """Проверяет подпись, срок жизни и тип токена."""
    try:
        raw = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Срок действия токена истёк") from exc
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Некорректный токен") from exc

    if raw.get("typ") != expected.value:
        raise AuthenticationError("Неверный тип токена")

    return TokenPayload(
        subject=str(raw["sub"]),
        token_type=TokenType(raw["typ"]),
        session_id=str(raw.get("sid", "")),
        expires_at=datetime.fromtimestamp(raw["exp"], tz=UTC),
        raw=raw,
    )


class SecretBox:
    """Симметричное шифрование секретов интеграций перед записью в БД.

    Ключи внешних сервисов (OpenRouter, Perplexity, S3), которые администратор
    вводит через админ-панель, не должны лежать в БД открытым текстом.
    """

    def __init__(self, key: str) -> None:
        self._fernet = Fernet(self._normalize_key(key))

    @staticmethod
    def _normalize_key(key: str) -> bytes:
        """Принимает готовый Fernet-ключ либо любую строку, приводя её к 32 байтам."""
        if not key:
            raise ValueError("SECRET_ENCRYPTION_KEY не задан")
        try:
            candidate = key.encode()
            Fernet(candidate)
        except (ValueError, TypeError):
            digest = hashlib.sha256(key.encode()).digest()
            candidate = base64.urlsafe_b64encode(digest)
        return candidate

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise ValueError("Не удалось расшифровать секрет") from exc


def mask_secret(value: str, visible: int = 4) -> str:
    """Маскирует секрет для показа в UI: `sk-...abcd`."""
    if not value:
        return ""
    if len(value) <= visible:
        return "*" * len(value)
    return f"{'*' * 8}{value[-visible:]}"
