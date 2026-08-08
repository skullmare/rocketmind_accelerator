"""Векторное хранилище поверх PostgreSQL + pgvector.

Абстракция намеренно узкая (`index`, `search`, `delete`): она описывает то, что
нужно системе, а не возможности конкретной БД. Если объём знаний вырастет до
уровня, где pgvector перестанет справляться, замена на выделенный векторный
движок затронет только этот файл.

Безопасность: поиск ВСЕГДА ограничен списком `knowledge_base_ids` и проверкой
принадлежности базы знаний компании (или её глобальностью). Запрос без этих
ограничений построить невозможно — они обязательные поля `VectorSearchQuery`.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers.base import EmbeddingProvider
from app.core.logging import get_logger
from app.db.models import Document, DocumentChunk, KnowledgeBase

log = get_logger(__name__)

MAX_SEARCH_LIMIT = 20
#: Косинусная дистанция; чем меньше, тем ближе. Фрагменты дальше порога отбрасываем.
DEFAULT_MAX_DISTANCE = 0.65


@dataclass(frozen=True, slots=True)
class VectorSearchQuery:
    """Параметры поиска. Изоляция задаётся обязательными полями."""

    text: str
    knowledge_base_ids: list[UUID]
    company_id: UUID
    limit: int = 5
    max_distance: float = DEFAULT_MAX_DISTANCE


@dataclass(frozen=True, slots=True)
class VectorMatch:
    """Найденный фрагмент."""

    chunk_id: UUID
    document_id: UUID
    document_title: str
    content: str
    distance: float

    @property
    def score(self) -> float:
        """Нормализованная близость 0..1 для отображения в UI."""
        return max(0.0, 1.0 - self.distance)


class VectorStore:
    """Индексация и поиск по фрагментам документов."""

    def __init__(self, session: AsyncSession, embeddings: EmbeddingProvider) -> None:
        self._session = session
        self._embeddings = embeddings

    async def index_chunks(
        self,
        *,
        document: Document,
        contents: list[str],
    ) -> int:
        """Считает эмбеддинги и сохраняет фрагменты документа."""
        if not contents:
            return 0

        vectors = await self._embeddings.embed(contents)
        if len(vectors) != len(contents):
            raise ValueError("Провайдер вернул неверное количество эмбеддингов")

        from app.knowledge.chunking import estimate_tokens

        for ordinal, (content, vector) in enumerate(zip(contents, vectors, strict=True)):
            self._session.add(
                DocumentChunk(
                    document_id=document.id,
                    knowledge_base_id=document.knowledge_base_id,
                    ordinal=ordinal,
                    content=content,
                    token_count=estimate_tokens(content),
                    embedding=vector,
                    chunk_metadata={"document_title": document.title},
                )
            )
        await self._session.flush()
        return len(contents)

    async def search(self, query: VectorSearchQuery) -> list[VectorMatch]:
        """Ищет ближайшие фрагменты в разрешённых базах знаний."""
        if not query.text.strip() or not query.knowledge_base_ids:
            return []

        allowed_ids = await self._filter_allowed_bases(query.knowledge_base_ids, query.company_id)
        if not allowed_ids:
            log.warning("vector_search_no_allowed_bases", company_id=str(query.company_id))
            return []

        vectors = await self._embeddings.embed([query.text])
        if not vectors:
            return []
        embedding = vectors[0]

        distance = DocumentChunk.embedding.cosine_distance(embedding).label("distance")
        statement = (
            select(DocumentChunk, Document.title, distance)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.knowledge_base_id.in_(allowed_ids),
                distance < query.max_distance,
            )
            .order_by(distance)
            .limit(min(query.limit, MAX_SEARCH_LIMIT))
        )
        rows = await self._session.execute(statement)

        return [
            VectorMatch(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                content=chunk.content,
                distance=float(dist),
            )
            for chunk, title, dist in rows.all()
        ]

    async def _filter_allowed_bases(self, requested: list[UUID], company_id: UUID) -> list[UUID]:
        """Оставляет только базы знаний компании и глобальные базы платформы."""
        rows = await self._session.execute(
            select(KnowledgeBase.id).where(
                KnowledgeBase.id.in_(requested),
                KnowledgeBase.is_active.is_(True),
                (KnowledgeBase.company_id == company_id) | (KnowledgeBase.company_id.is_(None)),
            )
        )
        return list(rows.scalars())

    async def delete_document_chunks(self, document_id: UUID) -> None:
        """Удаляет все фрагменты документа (при переиндексации или удалении)."""
        await self._session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
        )
