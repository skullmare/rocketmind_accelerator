"""Файлы пользователей: загрузка, скачивание, удаление.

Принципы изоляции:
  * файл принадлежит компании, и ключ объекта содержит `company_id`;
    исключение — файлы платформы (`company_id = None`, документы глобальных
    баз знаний): они лежат в префиксе `platform/` и недоступны через
    пользовательские маршруты;
  * прямых публичных ссылок нет — только presigned-URL с коротким TTL,
    выдаваемая после проверки прав в API;
  * тип файла определяется по содержимому, а не по расширению;
  * действия с файлами пишутся в аудит.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import FilePurpose, FileScanStatus, StoredFile, User
from app.storage.s3 import S3Storage, UploadTarget
from app.storage.validation import validate_upload

log = get_logger(__name__)


class FileService:
    """Операции с пользовательскими файлами."""

    def __init__(
        self,
        session: AsyncSession,
        storage: S3Storage,
        settings: Settings,
    ) -> None:
        self._session = session
        self._storage = storage
        self._settings = settings

    async def upload(
        self,
        *,
        company_id: UUID | None,
        project_id: UUID | None,
        uploader: User,
        data: bytes,
        filename: str,
        content_type: str,
        purpose: FilePurpose,
    ) -> StoredFile:
        """Проверяет файл, кладёт в хранилище и создаёт запись.

        `company_id = None` — загрузка платформы (глобальная база знаний):
        такой файл принадлежит не компании, а самой платформе.

        `purpose` обязателен: по содержимому не отличить документ базы знаний
        от аватарки агента, а обращаются с ними по-разному.
        """
        validated = validate_upload(
            data=data,
            declared_filename=filename,
            declared_content_type=content_type,
            max_size_bytes=self._settings.max_upload_size_bytes,
        )

        existing = await self._find_by_checksum(company_id, validated.checksum, purpose)
        if existing is not None:
            # Тот же файл уже загружен этой компанией — не дублируем в хранилище.
            log.info("file_deduplicated", file_id=str(existing.id))
            return existing

        key = UploadTarget(
            company_id=company_id, project_id=project_id, filename=validated.filename
        ).build_key()
        await self._storage.upload(
            key=key,
            data=data,
            content_type=validated.content_type,
            metadata={
                "company_id": str(company_id) if company_id else "platform",
                "uploader": str(uploader.id),
            },
        )

        stored = StoredFile(
            company_id=company_id,
            project_id=project_id,
            uploaded_by=uploader.id,
            bucket=self._storage.bucket,
            object_key=key,
            filename=validated.filename,
            content_type=validated.content_type,
            size_bytes=validated.size_bytes,
            checksum=validated.checksum,
            purpose=purpose,
            # На MVP антивирусной проверки нет: помечаем как ожидающую,
            # чтобы включение сканера не потребовало миграции данных.
            scan_status=FileScanStatus.pending,
        )
        self._session.add(stored)
        await self._session.flush()
        return stored

    async def _find_by_checksum(
        self, company_id: UUID | None, checksum: str, purpose: FilePurpose
    ) -> StoredFile | None:
        """Ищет уже загруженный такой же файл того же назначения.

        Назначение входит в условие намеренно: одна и та же картинка может
        быть и аватаркой агента, и вложением переписки, но это разные файлы
        с разной судьбой — переиспользовать запись между назначениями значит
        смешать их.
        """
        owner = (
            StoredFile.company_id.is_(None)
            if company_id is None
            else StoredFile.company_id == company_id
        )
        result = await self._session.execute(
            select(StoredFile)
            .where(owner, StoredFile.checksum == checksum, StoredFile.purpose == purpose)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def download_url(self, stored: StoredFile) -> str:
        """Временная ссылка на скачивание."""
        return await self._storage.presigned_download_url(
            stored.object_key, filename=stored.filename
        )

    async def read(self, stored: StoredFile) -> bytes:
        """Содержимое файла. Нужно там, где байты отдаёт сам API, а не ссылка."""
        return await self._storage.download(stored.object_key)

    async def delete(self, stored: StoredFile) -> None:
        """Удаляет файл из хранилища и из БД."""
        await self._storage.delete(stored.object_key)
        await self._session.delete(stored)
        await self._session.flush()

    async def list_for_project(self, project_id: UUID, *, limit: int = 100) -> list[StoredFile]:
        rows = await self._session.execute(
            select(StoredFile)
            .where(StoredFile.project_id == project_id)
            .order_by(desc(StoredFile.created_at))
            .limit(limit)
        )
        return list(rows.scalars())

    async def list_for_company(self, company_id: UUID, *, limit: int = 200) -> list[StoredFile]:
        rows = await self._session.execute(
            select(StoredFile)
            .where(StoredFile.company_id == company_id)
            .order_by(desc(StoredFile.created_at))
            .limit(limit)
        )
        return list(rows.scalars())

    async def load_text(self, stored: StoredFile) -> str:
        """Извлекает текст файла для передачи агенту."""
        from app.knowledge.extraction import extract_text

        data = await self._storage.download(stored.object_key)
        return extract_text(data, stored.content_type)
