"""Отправка писем.

Два бэкенда: `console` (разработка — письмо печатается в лог) и `smtp`.
Интерфейс один, поэтому переход на транзакционный сервис (SES, Postmark)
сведётся к новой реализации `EmailBackend`.
"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage
from typing import Protocol

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)


class EmailBackend(Protocol):
    async def send(self, *, to: str, subject: str, body: str) -> None: ...


class ConsoleEmailBackend:
    """Пишет письмо в лог. Используется в разработке и тестах."""

    async def send(self, *, to: str, subject: str, body: str) -> None:
        log.info("email_console", to=to, subject=subject, body=body)


class SMTPEmailBackend:
    """Отправка через SMTP. Блокирующий вызов вынесен в пул потоков."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send(self, *, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self._settings.smtp_from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        await asyncio.get_running_loop().run_in_executor(None, self._send_sync, message)

    def _send_sync(self, message: EmailMessage) -> None:
        settings = self._settings
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            if settings.smtp_tls:
                server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)


def create_email_backend(settings: Settings) -> EmailBackend:
    if settings.email_backend == "smtp" and settings.smtp_host:
        return SMTPEmailBackend(settings)
    return ConsoleEmailBackend()


class EmailService:
    """Прикладные письма системы."""

    def __init__(self, backend: EmailBackend, settings: Settings) -> None:
        self._backend = backend
        self._settings = settings

    async def send_login_code(self, email: str, code: str) -> None:
        """Письмо с одноразовым кодом входа."""
        minutes = self._settings.otp_ttl_seconds // 60
        await self._backend.send(
            to=email,
            subject=f"{code} — код входа в R-Accelerator",
            body=(
                f"Ваш код для входа в R-Accelerator: {code}\n\n"
                f"Код действует {minutes} минут и может быть использован один раз.\n"
                "Если вы не запрашивали вход, просто проигнорируйте это письмо."
            ),
        )

    async def send_invitation(self, email: str, company_name: str, inviter: str) -> None:
        await self._backend.send(
            to=email,
            subject=f"{inviter} приглашает вас в {company_name} на R-Accelerator",
            body=(
                f"{inviter} приглашает вас присоединиться к компании «{company_name}» "
                f"в R-Accelerator.\n\nВойдите по адресу: {self._settings.frontend_url}/login\n"
                "Вход выполняется по коду, который придёт на этот адрес."
            ),
        )
