"""Безопасный HTTP-клиент для исходящих запросов (SSRF-guard).

Любой вызов внешнего мира из инструментов агентов идёт через этот модуль.
Правила:
  * только схема https (http разрешён лишь для явно доверенных внутренних хостов);
  * резолв DNS выполняется до запроса, приватные/loopback/link-local адреса запрещены;
  * редиректы запрещены (иначе SSRF-проверка обходится вторым хопом);
  * жёсткий таймаут и ограничение размера ответа.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.core.errors import ExternalServiceError, GuardrailViolation
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
_BLOCKED_PORTS = {22, 23, 25, 3306, 5432, 6379, 9200, 11211, 27017}


@dataclass(frozen=True, slots=True)
class SafeRequestPolicy:
    """Политика исходящего запроса."""

    timeout_seconds: float = 30.0
    max_bytes: int = MAX_RESPONSE_BYTES
    allow_http: bool = False


def _is_public_address(host: str) -> bool:
    """Проверяет, что все A/AAAA-записи хоста ведут в публичную сеть."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise GuardrailViolation(f"Не удалось разрешить хост: {host}") from exc

    if not infos:
        return False

    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            return False
    return True


def assert_url_is_safe(url: str, policy: SafeRequestPolicy | None = None) -> None:
    """Бросает `GuardrailViolation`, если URL нельзя запрашивать."""
    policy = policy or SafeRequestPolicy()
    parsed = urlparse(url)

    allowed_schemes = {"https", "http"} if policy.allow_http else {"https"}
    if parsed.scheme not in allowed_schemes:
        raise GuardrailViolation(f"Схема {parsed.scheme!r} запрещена")

    if not parsed.hostname:
        raise GuardrailViolation("URL не содержит хоста")

    if parsed.port and parsed.port in _BLOCKED_PORTS:
        raise GuardrailViolation(f"Порт {parsed.port} запрещён")

    if not _is_public_address(parsed.hostname):
        raise GuardrailViolation("Запросы во внутреннюю сеть запрещены")


async def safe_get_text(
    url: str,
    *,
    policy: SafeRequestPolicy | None = None,
    headers: dict[str, str] | None = None,
) -> str:
    """Безопасно скачивает текстовое содержимое по URL."""
    policy = policy or SafeRequestPolicy()
    assert_url_is_safe(url, policy)

    async with httpx.AsyncClient(timeout=policy.timeout_seconds, follow_redirects=False) as client:
        try:
            response = await client.get(url, headers=headers or {})
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"Ошибка запроса к {urlparse(url).hostname}") from exc

    if response.status_code >= 400:
        raise ExternalServiceError(
            f"Внешний сервис вернул {response.status_code}",
            details={"host": urlparse(url).hostname},
        )

    content = response.content[: policy.max_bytes]
    return content.decode(response.encoding or "utf-8", errors="replace")


def build_api_client(
    base_url: str, *, timeout: float, headers: dict[str, str]
) -> httpx.AsyncClient:
    """Создаёт клиент для доверенного API-провайдера (OpenRouter, Perplexity).

    Хост провайдера задан в конфигурации администратором, поэтому DNS-проверка
    здесь не нужна — важны таймаут, запрет редиректов и пул соединений.
    """
    return httpx.AsyncClient(
        base_url=base_url,
        timeout=httpx.Timeout(timeout, connect=10.0),
        headers=headers,
        follow_redirects=False,
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
    )
