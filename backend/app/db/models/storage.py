"""Метаданные файлов в S3-совместимом хранилище.

Сами файлы лежат в Timeweb S3. Приватность обеспечивается тем, что бакет
закрыт, а доступ выдаётся только временными presigned-ссылками после
проверки прав в API. Ключ объекта включает company_id — это даёт понятную
изоляцию и позволяет применять политики на уровне префикса.
"""

from __future__ import annotations

import uuid

from sqlalchemy import BigInteger, Boolean, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import FilePurpose, FileScanStatus


class StoredFile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Запись о файле, загруженном пользователем или сгенерированном системой."""

    __tablename__ = "files"

    # NULL — файл платформы, а не компании (документ глобальной базы знаний).
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL")
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    bucket: Mapped[str] = mapped_column(String(120), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str] = mapped_column(String(160), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    checksum: Mapped[str | None] = mapped_column(String(64))

    scan_status: Mapped[str] = mapped_column(
        String(32), default=FileScanStatus.pending, nullable=False
    )
    # Зачем файл загружен. Хранилище общее для документов баз знаний, вложений
    # переписки и аватарок агентов, и по содержимому их не различить: назначение
    # известно только тому, кто загружал, поэтому фиксируется здесь.
    purpose: Mapped[str] = mapped_column(
        String(32),
        default=FilePurpose.chat_attachment,
        server_default=FilePurpose.chat_attachment.value,
        nullable=False,
        index=True,
    )
    # Файл, созданный системой (например, итоговый PDF), а не загруженный пользователем.
    is_generated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    file_metadata: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
