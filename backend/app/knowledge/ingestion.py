"""Конвейер загрузки документа в базу знаний.

Этапы: скачать из S3 → извлечь текст → разбить на фрагменты → посчитать
эмбеддинги → сохранить. Выполняется в фоновой задаче: индексация большого PDF
занимает десятки секунд и не должна держать HTTP-запрос.

Конвейер идемпотентен: повторная индексация удаляет старые фрагменты, поэтому
перезапуск задачи не создаёт дублей.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, ValidationError
from app.core.logging import get_logger
from app.db.models import Document, DocumentStatus, KnowledgeBase, StoredFile
from app.knowledge.chunking import split_text
from app.knowledge.extraction import extract_text
from app.knowledge.vector_store import VectorStore
from app.storage.s3 import S3Storage

log = get_logger(__name__)


class DocumentIngestionPipeline:
    """Индексация документа в векторное хранилище."""

    def __init__(
        self, session: AsyncSession, storage: S3Storage, vector_store: VectorStore
    ) -> None:
        self._session = session
        self._storage = storage
        self._vector_store = vector_store

    async def ingest(self, document_id: UUID) -> int:
        """Индексирует документ и возвращает количество созданных фрагментов."""
        document = await self._session.get(Document, document_id)
        if document is None:
            raise NotFound("Документ не найден")

        knowledge_base = await self._session.get(KnowledgeBase, document.knowledge_base_id)
        if knowledge_base is None:
            raise NotFound("База знаний не найдена")

        await self._set_status(document, DocumentStatus.processing)

        try:
            content = await self._load_content(document)
            text = extract_text(content.data, content.content_type)
            chunks = split_text(
                text,
                chunk_size=knowledge_base.chunk_size,
                overlap=knowledge_base.chunk_overlap,
            )
            if not chunks:
                raise ValidationError("Документ не содержит текста для индексации")

            # Переиндексация: убираем прошлые фрагменты перед записью новых.
            await self._vector_store.delete_document_chunks(document.id)
            indexed = await self._vector_store.index_chunks(
                document=document, contents=[chunk.content for chunk in chunks]
            )

            document.chunk_count = indexed
            document.token_count = sum(chunk.estimated_tokens for chunk in chunks)
            document.status = DocumentStatus.indexed
            document.error_message = None
            await self._refresh_document_count(knowledge_base.id)
            await self._session.flush()

            log.info(
                "document_indexed",
                document_id=str(document.id),
                knowledge_base_id=str(knowledge_base.id),
                chunks=indexed,
            )
            return indexed

        except Exception as exc:
            document.status = DocumentStatus.failed
            document.error_message = str(exc)[:500]
            await self._session.flush()
            log.warning("document_ingestion_failed", document_id=str(document.id), error=str(exc))
            raise

    async def _load_content(self, document: Document) -> DocumentContent:
        if document.file_id is None:
            raise ValidationError("У документа нет привязанного файла")

        stored_file = await self._session.get(StoredFile, document.file_id)
        if stored_file is None:
            raise NotFound("Файл документа не найден")

        data = await self._storage.download(stored_file.object_key)
        return DocumentContent(data=data, content_type=stored_file.content_type)

    async def _set_status(self, document: Document, status: DocumentStatus) -> None:
        document.status = status
        await self._session.flush()

    async def _refresh_document_count(self, knowledge_base_id: UUID) -> None:
        """Пересчитывает количество проиндексированных документов базы знаний."""
        total = await self._session.scalar(
            select(func.count(Document.id)).where(
                Document.knowledge_base_id == knowledge_base_id,
                Document.status == DocumentStatus.indexed,
            )
        )
        await self._session.execute(
            update(KnowledgeBase)
            .where(KnowledgeBase.id == knowledge_base_id)
            .values(document_count=int(total or 0))
        )


class DocumentContent:
    """Содержимое файла документа."""

    __slots__ = ("content_type", "data")

    def __init__(self, data: bytes, content_type: str) -> None:
        self.data = data
        self.content_type = content_type
