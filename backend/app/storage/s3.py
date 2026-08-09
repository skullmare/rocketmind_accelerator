"""Клиент S3-совместимого хранилища Timeweb.

Принципы:
  * бакет полностью приватный; публичных ссылок не существует;
  * доступ выдаётся только временной presigned-ссылкой после проверки прав;
  * ключ объекта детерминированно содержит `company_id` — изоляция видна прямо
    в структуре хранилища и позволяет применять политики по префиксу;
  * boto3 синхронный, поэтому вызовы выносятся в пул потоков: блокировать
    event loop операциями ввода-вывода нельзя.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings
from app.core.errors import ExternalServiceError, NotFound
from app.core.logging import get_logger
from app.storage.validation import object_key_slug

log = get_logger(__name__)


def _header_safe_metadata(metadata: dict[str, str] | None) -> dict[str, str]:
    """Приводит имена метаданных к виду, безопасному для HTTP-заголовков.

    Метаданные уезжают заголовками `x-amz-meta-<имя>` и входят в подпись SigV4.
    Подчёркивание в имени заголовка формально допустимо, но шлюзы
    S3-совместимых хранилищ его нормализуют, и посчитанная клиентом подпись у
    сервера не сходится: запись отбивается `SignatureDoesNotMatch`. AWS так не
    делает, поэтому расхождение всплывает только на стороннем S3.

    Имена приводятся здесь, а не у вызывающих: ограничение принадлежит
    транспорту, а не доменной логике, — и одно место закрывает всех.
    """
    return {name.replace("_", "-").lower(): value for name, value in (metadata or {}).items()}


def _content_disposition(filename: str) -> str:
    """Заголовок скачивания для имени с кириллицей — по RFC 6266.

    Значение уходит в подписанный параметр ссылки и возвращается хранилищем
    как HTTP-заголовок, а заголовки кодируются latin-1: сырое `filename="Отчёт.pdf"`
    хранилище либо отвергает, либо отдаёт байты, из которых браузер собирает
    нечитаемое имя. Поэтому имя дублируется: ASCII-вариант для старых клиентов
    и `filename*` в UTF-8 — его понимают все актуальные браузеры.
    """
    return (
        f'attachment; filename="{object_key_slug(filename)}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


@dataclass(frozen=True, slots=True)
class UploadTarget:
    """Куда положить объект.

    `company_id = None` — файл платформы (например, документ глобальной базы
    знаний). Он лежит в отдельном префиксе `platform/`, поэтому политики по
    префиксу `companies/` продолжают описывать ровно данные компаний.
    """

    company_id: UUID | None
    project_id: UUID | None
    filename: str
    kind: str = "uploads"

    def build_key(self) -> str:
        """Формирует ключ объекта: companies/{company}/{kind}/{date}/{uuid}_{name}.

        Имя приводится к ASCII без пробелов: ключ участвует в подписи запроса,
        и не всякое S3-совместимое хранилище кодирует его так же, как клиент.
        Уникальность даёт uuid, а не имя, поэтому упрощение ничего не ломает.
        """
        today = datetime.now(UTC).strftime("%Y/%m/%d")
        scope = f"projects/{self.project_id}/" if self.project_id else ""
        owner = f"companies/{self.company_id}" if self.company_id else "platform"
        name = object_key_slug(self.filename)
        return f"{owner}/{scope}{self.kind}/{today}/{uuid4().hex}_{name}"


class S3Storage:
    """Асинхронная обёртка над S3 API."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.s3_bucket
        self._presigned_ttl = settings.s3_presigned_ttl_seconds
        self._client = self._build_client(settings, settings.s3_endpoint_url)

        # Отдельный клиент для временных ссылок нужен, когда backend и браузер
        # видят хранилище по разным адресам (локальный MinIO): подпись SigV4
        # включает хост, поэтому ссылка должна подписываться тем адресом,
        # по которому пользователь реально пойдёт.
        browser_endpoint = settings.s3_browser_endpoint
        self._presign_client = (
            self._client
            if browser_endpoint == settings.s3_endpoint_url
            else self._build_client(settings, browser_endpoint)
        )

    @staticmethod
    def _build_client(settings: Settings, endpoint_url: str) -> Any:
        return boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
            config=BotoConfig(
                signature_version="s3v4",
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=10,
                read_timeout=60,
            ),
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    async def _run(self, func: Any, /, **kwargs: Any) -> Any:
        """Выполняет блокирующий вызов boto3 в пуле потоков."""
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, partial(func, **kwargs))
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404"}:
                raise NotFound("Файл не найден в хранилище") from exc
            # Не `code`: под этим ключом редактор логов вырезает одноразовые
            # коды входа, и вместе с ними исчезала бы причина отказа хранилища
            # (NoSuchBucket, AccessDenied, SignatureDoesNotMatch) — то самое,
            # ради чего эта запись и делается.
            log.error("s3_client_error", s3_code=code, bucket=self._bucket)
            raise ExternalServiceError("Ошибка файлового хранилища") from exc
        except BotoCoreError as exc:
            log.error("s3_transport_error", error=str(exc))
            raise ExternalServiceError("Файловое хранилище недоступно") from exc

    async def upload(
        self,
        *,
        key: str,
        data: bytes,
        content_type: str,
        metadata: dict[str, str] | None = None,
    ) -> str:
        """Загружает объект и возвращает его ключ."""
        await self._run(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            Metadata=_header_safe_metadata(metadata),
            # Явно запрещаем публичный доступ на уровне объекта.
            ACL="private",
        )
        log.info("s3_upload", key=key, size_bytes=len(data))
        return key

    async def download(self, key: str) -> bytes:
        """Скачивает объект целиком (используется индексацией документов)."""
        response = await self._run(self._client.get_object, Bucket=self._bucket, Key=key)
        return response["Body"].read()

    async def delete(self, key: str) -> None:
        await self._run(self._client.delete_object, Bucket=self._bucket, Key=key)
        log.info("s3_delete", key=key)

    async def presigned_download_url(
        self, key: str, *, filename: str | None = None, ttl_seconds: int | None = None
    ) -> str:
        """Временная ссылка на скачивание.

        `ResponseContentDisposition` заставляет браузер скачивать файл, а не
        исполнять его в контексте домена — защита от XSS через загруженный файл.
        """
        params: dict[str, Any] = {"Bucket": self._bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = _content_disposition(filename)
        return await self._run(
            self._presign_client.generate_presigned_url,
            ClientMethod="get_object",
            Params=params,
            ExpiresIn=ttl_seconds or self._presigned_ttl,
        )

    async def ensure_bucket(self) -> None:
        """Создаёт бакет, если его нет (удобно для локальной разработки)."""
        try:
            await self._run(self._client.head_bucket, Bucket=self._bucket)
        except (ExternalServiceError, NotFound):
            try:
                await self._run(self._client.create_bucket, Bucket=self._bucket)
                log.info("s3_bucket_created", bucket=self._bucket)
            except Exception as exc:  # noqa: BLE001
                log.warning("s3_bucket_create_failed", error=str(exc))
