"""Адаптер платёжного провайдера ЮKassa.

Единственное место в системе, знающее про HTTP-API ЮKassa. Используется
собственный клиент поверх httpx, а не официальный SDK: SDK синхронный
(requests) и в async-приложении блокировал бы event loop, а нужный нам объём
API — два метода: создать платёж и прочитать его состояние.

Безопасность:
  * секреты магазина приходят из окружения и не логируются;
  * уведомление провайдера не считается источником правды — по нему мы лишь
    узнаём идентификатор платежа и перечитываем платёж из API;
  * каждое создание платежа идёт со своим ключом идемпотентности, поэтому
    повторный запрос не создаёт второй платёж.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx

from app.core.errors import ExternalServiceError, ValidationError
from app.core.logging import get_logger
from app.core.net import build_api_client

log = get_logger(__name__)

YOOKASSA_API_URL = "https://api.yookassa.ru/v3"
REQUEST_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True, slots=True)
class YooKassaPayment:
    """Платёж в терминах провайдера."""

    id: str
    status: str
    amount_rub: Decimal
    currency: str
    confirmation_url: str | None
    metadata: dict[str, Any]

    @property
    def is_succeeded(self) -> bool:
        return self.status == "succeeded"


class YooKassaClient:
    """Клиент платёжного API ЮKassa."""

    def __init__(self, *, shop_id: str, secret_key: str, base_url: str = YOOKASSA_API_URL) -> None:
        if not shop_id or not secret_key:
            raise ValidationError(
                "Приём платежей не настроен: задайте YOOKASSA_SHOP_ID и YOOKASSA_SECRET_KEY"
            )
        credentials = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()
        self._client = build_api_client(
            base_url,
            timeout=REQUEST_TIMEOUT_SECONDS,
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/json",
            },
        )

    async def create_payment(
        self,
        *,
        amount_rub: Decimal,
        description: str,
        return_url: str,
        company_id: UUID,
        idempotence_key: str | None = None,
    ) -> YooKassaPayment:
        """Создаёт платёж и возвращает ссылку на страницу оплаты."""
        payload = {
            "amount": {"value": f"{amount_rub:.2f}", "currency": "RUB"},
            "capture": True,
            "confirmation": {"type": "redirect", "return_url": return_url},
            "description": description[:128],
            "metadata": {"company_id": str(company_id)},
        }
        data = await self._request(
            "POST",
            "/payments",
            json=payload,
            headers={"Idempotence-Key": idempotence_key or uuid4().hex},
        )
        return parse_payment(data)

    async def get_payment(self, payment_id: str) -> YooKassaPayment:
        """Читает актуальное состояние платежа."""
        return parse_payment(await self._request("GET", f"/payments/{payment_id}"))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise ExternalServiceError("Платёжный сервис недоступен") from exc

        if response.status_code >= 400:
            # Тело ответа может содержать данные магазина — наружу не отдаём.
            log.error("yookassa_error", status=response.status_code, path=path)
            raise ExternalServiceError(f"Платёжный сервис вернул ошибку {response.status_code}")
        return response.json()

    async def aclose(self) -> None:
        await self._client.aclose()


def parse_payment(data: dict[str, Any]) -> YooKassaPayment:
    """Разбирает ответ API в доменный объект."""
    amount = data.get("amount") or {}
    confirmation = data.get("confirmation") or {}
    return YooKassaPayment(
        id=str(data.get("id") or ""),
        status=str(data.get("status") or "pending"),
        amount_rub=Decimal(str(amount.get("value") or "0")),
        currency=str(amount.get("currency") or "RUB"),
        confirmation_url=confirmation.get("confirmation_url"),
        metadata=data.get("metadata") or {},
    )


def extract_payment_id(notification: dict[str, Any]) -> str:
    """Достаёт идентификатор платежа из уведомления провайдера.

    Больше из уведомления ничего не берётся: сумма и статус перечитываются
    из API, поэтому подделанное уведомление не может зачислить деньги.
    """
    payment_id = ((notification.get("object") or {}).get("id")) or notification.get("id")
    if not payment_id:
        raise ValidationError("Уведомление не содержит идентификатор платежа")
    return str(payment_id)
