"""Управление AI-инфраструктурой: агенты, инструменты, модели, знания.

Всё, что здесь происходит, — это редактирование конфигурации системы.
Ключевые инварианты, которые сервис обязан защищать:

  * Alex (`is_system = True`) нельзя удалить — только редактировать;
  * `key` агента и инструмента неизменяем: на него ссылаются история ходов,
    записи потребления и планы;
  * модель по умолчанию всегда ровно одна;
  * инструмент нельзя создать с неизвестной реализацией.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.providers.catalog import CatalogModel
from app.ai.tools.registry import TOOL_IMPLEMENTATIONS
from app.core.errors import Conflict, NotFound, ValidationError
from app.core.logging import get_logger
from app.core.text import slugify
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    AIModel,
    Document,
    DocumentStatus,
    FilePurpose,
    KnowledgeBase,
    StoredFile,
    Tool,
)

log = get_logger(__name__)


class AgentAdminService:
    """CRUD агентов и их связей."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self, *, include_inactive: bool = True) -> list[Agent]:
        statement = (
            select(Agent)
            .order_by(Agent.sort_order, Agent.name)
            .options(selectinload(Agent.tool_links), selectinload(Agent.knowledge_links))
        )
        if not include_inactive:
            statement = statement.where(Agent.is_active.is_(True))
        rows = await self._session.execute(statement)
        return list(rows.scalars())

    async def get(self, agent_id: UUID) -> Agent:
        """Агент вместе с подключёнными инструментами и базами знаний."""
        result = await self._session.execute(
            select(Agent)
            .where(Agent.id == agent_id)
            .options(selectinload(Agent.tool_links), selectinload(Agent.knowledge_links))
        )
        agent = result.scalar_one_or_none()
        if agent is None:
            raise NotFound("Агент не найден")
        return agent

    async def create(self, payload: dict[str, Any]) -> Agent:
        """Создаёт агента. Ключ должен быть уникален."""
        key = str(payload["key"])
        existing = await self._session.execute(select(Agent).where(Agent.key == key))
        if existing.scalar_one_or_none() is not None:
            raise Conflict(f"Агент с ключом «{key}» уже существует")

        await self._assert_model_exists(payload.get("model_id"))
        agent = Agent(**payload)
        self._session.add(agent)
        await self._session.flush()
        log.info("agent_created", agent_key=agent.key)
        return agent

    async def update(self, agent_id: UUID, payload: dict[str, Any]) -> Agent:
        """Обновляет агента. Ключ и системный признак не меняются."""
        agent = await self.get(agent_id)
        payload.pop("key", None)
        payload.pop("is_system", None)

        if "model_id" in payload:
            await self._assert_model_exists(payload["model_id"])
        if agent.is_system and payload.get("is_active") is False:
            raise Conflict("Центрального агента Alex нельзя деактивировать")

        for field, value in payload.items():
            setattr(agent, field, value)
        agent.version += 1
        await self._session.flush()
        log.info("agent_updated", agent_key=agent.key, version=agent.version)
        return agent

    async def delete(self, agent_id: UUID) -> None:
        """Удаляет агента. Alex защищён от удаления."""
        agent = await self.get(agent_id)
        if agent.is_system:
            raise Conflict("Центрального агента Alex удалить нельзя")

        await self._session.delete(agent)
        await self._session.flush()
        log.info("agent_deleted", agent_key=agent.key)

    async def set_tools(self, agent_id: UUID, tool_ids: list[UUID]) -> Agent:
        """Заменяет набор инструментов агента."""
        agent = await self.get(agent_id)
        await self._assert_tools_exist(tool_ids)

        await self._session.execute(delete(AgentTool).where(AgentTool.agent_id == agent.id))
        for tool_id in dict.fromkeys(tool_ids):
            self._session.add(AgentTool(agent_id=agent.id, tool_id=tool_id))
        await self._session.flush()

        # Связи в загруженном объекте устарели после массовой замены —
        # перечитываем, чтобы ответ отражал фактическое состояние.
        await self._session.refresh(agent, ["tool_links"])
        return agent

    async def set_knowledge_bases(self, agent_id: UUID, base_ids: list[UUID]) -> Agent:
        """Заменяет набор баз знаний агента."""
        agent = await self.get(agent_id)
        found = await self._session.execute(
            select(func.count(KnowledgeBase.id)).where(KnowledgeBase.id.in_(base_ids))
        )
        if int(found.scalar_one() or 0) != len(set(base_ids)):
            raise NotFound("Часть баз знаний не найдена")

        await self._session.execute(
            delete(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_id == agent.id)
        )
        for base_id in dict.fromkeys(base_ids):
            self._session.add(AgentKnowledgeBase(agent_id=agent.id, knowledge_base_id=base_id))
        await self._session.flush()
        await self._session.refresh(agent, ["knowledge_links"])
        return agent

    async def _assert_model_exists(self, model_id: UUID | None) -> None:
        if model_id is None:
            return
        if await self._session.get(AIModel, model_id) is None:
            raise NotFound("Указанная модель не найдена")

    async def _assert_tools_exist(self, tool_ids: list[UUID]) -> None:
        if not tool_ids:
            return
        found = await self._session.execute(
            select(func.count(Tool.id)).where(Tool.id.in_(tool_ids))
        )
        if int(found.scalar_one() or 0) != len(set(tool_ids)):
            raise NotFound("Часть инструментов не найдена")


class ToolAdminService:
    """CRUD инструментов."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[Tool]:
        rows = await self._session.execute(select(Tool).order_by(Tool.name))
        return list(rows.scalars())

    async def get(self, tool_id: UUID) -> Tool:
        tool = await self._session.get(Tool, tool_id)
        if tool is None:
            raise NotFound("Инструмент не найден")
        return tool

    async def create(self, payload: dict[str, Any]) -> Tool:
        """Создаёт инструмент поверх существующей реализации."""
        implementation = str(payload["implementation"])
        if implementation not in TOOL_IMPLEMENTATIONS:
            raise ValidationError(
                f"Неизвестная реализация «{implementation}»",
                details={"available": sorted(TOOL_IMPLEMENTATIONS)},
            )

        key = str(payload["key"])
        existing = await self._session.execute(select(Tool).where(Tool.key == key))
        if existing.scalar_one_or_none() is not None:
            raise Conflict(f"Инструмент с ключом «{key}» уже существует")

        tool = Tool(**payload)
        self._session.add(tool)
        await self._session.flush()
        return tool

    async def update(self, tool_id: UUID, payload: dict[str, Any]) -> Tool:
        tool = await self.get(tool_id)
        payload.pop("key", None)
        payload.pop("implementation", None)
        for field, value in payload.items():
            setattr(tool, field, value)
        await self._session.flush()
        return tool

    async def delete(self, tool_id: UUID) -> None:
        """Удаляет инструмент вместе со всеми его подключениями к агентам."""
        tool = await self.get(tool_id)
        await self._session.delete(tool)
        await self._session.flush()

    @staticmethod
    def available_implementations() -> list[str]:
        return sorted(TOOL_IMPLEMENTATIONS)


class ModelAdminService:
    """Модели, подключённые к платформе.

    Модели не заводятся вручную: их список и цены публикует OpenRouter.
    Администратор выбирает модель из каталога, а её характеристики приезжают
    вместе с ней — так прайс в системе не расходится с прайсом провайдера.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[AIModel]:
        rows = await self._session.execute(
            select(AIModel).order_by(AIModel.provider, AIModel.display_name)
        )
        return list(rows.scalars())

    async def get(self, model_id: UUID) -> AIModel:
        model = await self._session.get(AIModel, model_id)
        if model is None:
            raise NotFound("Модель не найдена")
        return model

    async def connected_keys(self) -> set[str]:
        """Идентификаторы уже подключённых моделей — чтобы каталог их отмечал."""
        rows = await self._session.execute(select(AIModel.model_key))
        return set(rows.scalars())

    async def import_from_catalog(self, catalog_model: CatalogModel) -> AIModel:
        """Подключает модель из каталога OpenRouter.

        Повторный импорт не создаёт дубль, а обновляет цены и лимиты: это же
        действие используется для синхронизации прайса.
        """
        existing = await self._session.execute(
            select(AIModel).where(
                AIModel.provider == "openrouter", AIModel.model_key == catalog_model.model_key
            )
        )
        model = existing.scalar_one_or_none()

        if model is None:
            model = AIModel(provider="openrouter", model_key=catalog_model.model_key)
            self._session.add(model)

        model.display_name = catalog_model.display_name
        model.description = catalog_model.description or None
        model.input_price_per_1m = catalog_model.input_price_per_1m
        model.output_price_per_1m = catalog_model.output_price_per_1m
        model.context_window = catalog_model.context_window
        model.max_output_tokens = catalog_model.max_output_tokens
        model.supports_tools = catalog_model.supports_tools
        model.supports_json_mode = catalog_model.supports_json_mode
        model.is_active = True
        await self._session.flush()

        # Первая подключённая модель обязана стать моделью по умолчанию:
        # без неё агенты без явной модели остались бы без исполнителя.
        if not await self._has_default():
            await self.set_default(model.id)

        log.info("model_imported", model_key=model.model_key)
        return model

    async def sync_prices(self, catalog_models: list[CatalogModel]) -> int:
        """Обновляет цены подключённых моделей по каталогу; возвращает их число."""
        by_key = {item.model_key: item for item in catalog_models}
        updated = 0
        for model in await self.list_all():
            catalog_model = by_key.get(model.model_key)
            if catalog_model is None:
                continue
            model.input_price_per_1m = catalog_model.input_price_per_1m
            model.output_price_per_1m = catalog_model.output_price_per_1m
            model.context_window = catalog_model.context_window
            updated += 1
        await self._session.flush()
        log.info("model_prices_synced", models=updated)
        return updated

    async def set_default(self, model_id: UUID) -> AIModel:
        """Назначает модель по умолчанию."""
        model = await self.get(model_id)
        model.is_default = True
        model.is_active = True
        await self._make_single_default(model.id)
        await self._session.flush()
        return model

    async def _has_default(self) -> bool:
        total = await self._session.scalar(
            select(func.count(AIModel.id)).where(AIModel.is_default.is_(True))
        )
        return bool(total)

    async def update(self, model_id: UUID, payload: dict[str, Any]) -> AIModel:
        """Обновляет модель. `is_default` снимается у всех остальных."""
        model = await self.get(model_id)
        for field, value in payload.items():
            setattr(model, field, value)

        if payload.get("is_default"):
            await self._make_single_default(model.id)
        await self._session.flush()
        return model

    async def delete(self, model_id: UUID) -> None:
        """Отключает модель. Агенты, ссылавшиеся на неё, перейдут на модель по умолчанию."""
        model = await self.get(model_id)
        if model.is_default:
            raise Conflict("Нельзя удалить модель по умолчанию — сначала назначьте другую")
        await self._session.delete(model)
        await self._session.flush()

    async def _make_single_default(self, model_id: UUID) -> None:
        """Гарантирует, что модель по умолчанию ровно одна.

        Модель по умолчанию используется агентами, которым модель не назначена
        явно, и служебными задачами (заголовки чатов, свёртка истории).
        """
        await self._session.execute(
            update(AIModel).where(AIModel.id != model_id).values(is_default=False)
        )
        log.info("default_model_changed", model_id=str(model_id))


class KnowledgeAdminService:
    """Базы знаний и документы."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_bases(self, *, company_id: UUID | None = None) -> list[KnowledgeBase]:
        statement = select(KnowledgeBase).order_by(KnowledgeBase.name)
        if company_id is not None:
            statement = statement.where(
                (KnowledgeBase.company_id == company_id) | (KnowledgeBase.company_id.is_(None))
            )
        rows = await self._session.execute(statement)
        return list(rows.scalars())

    async def get_base(self, base_id: UUID) -> KnowledgeBase:
        base = await self._session.get(KnowledgeBase, base_id)
        if base is None:
            raise NotFound("База знаний не найдена")
        return base

    async def create_base(self, payload: dict[str, Any]) -> KnowledgeBase:
        """Создаёт базу знаний.

        `slug` необязателен: если его не задали, он формируется из названия.
        Требовать от администратора вручную придумывать латинский
        идентификатор — лишний повод получить ошибку валидации.
        """
        company_id = payload.get("company_id")
        payload["slug"] = await self._unique_slug(
            str(payload.get("slug") or "") or str(payload["name"]), company_id
        )

        existing = await self._session.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.slug == payload["slug"],
                KnowledgeBase.company_id == company_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise Conflict(f"База знаний «{payload['slug']}» уже существует")

        base = KnowledgeBase(**payload)
        self._session.add(base)
        await self._session.flush()
        log.info("knowledge_base_created", slug=base.slug)
        return base

    async def _unique_slug(self, source: str, company_id: UUID | None) -> str:
        """Формирует свободный идентификатор базы знаний."""
        base = slugify(source) or "knowledge-base"

        taken = await self._session.execute(
            select(KnowledgeBase.slug).where(KnowledgeBase.company_id == company_id)
        )
        existing = set(taken.scalars())
        if base not in existing:
            return base

        for suffix in range(2, 100):
            candidate = f"{base}-{suffix}"
            if candidate not in existing:
                return candidate
        return f"{base}-{uuid4().hex[:6]}"

    async def delete_base(self, base_id: UUID) -> None:
        """Удаляет базу знаний вместе с документами и векторами (каскад в БД).

        Подключения базы к агентам снимаются тем же каскадом: агент просто
        перестаёт видеть эти документы, его собственная настройка не страдает.
        Исходные файлы в хранилище остаются — их можно переиспользовать.
        """
        base = await self.get_base(base_id)
        await self._session.delete(base)
        await self._session.flush()
        log.info("knowledge_base_deleted", slug=base.slug)

    async def list_documents(self, base_id: UUID) -> list[Document]:
        rows = await self._session.execute(
            select(Document)
            .where(Document.knowledge_base_id == base_id)
            .order_by(Document.created_at.desc())
        )
        return list(rows.scalars())

    async def create_document(
        self,
        *,
        knowledge_base_id: UUID,
        company_id: UUID | None,
        file_id: UUID,
        title: str,
        checksum: str | None,
    ) -> Document:
        """Регистрирует документ; индексация выполняется фоновой задачей."""
        document = Document(
            knowledge_base_id=knowledge_base_id,
            company_id=company_id,
            file_id=file_id,
            title=title[:500],
            source_type="upload",
            checksum=checksum,
        )
        self._session.add(document)
        await self._session.flush()
        return document

    async def attach_existing_file(
        self, *, knowledge_base_id: UUID, file_id: UUID, title: str | None = None
    ) -> Document:
        """Подключает к базе знаний уже загруженный файл.

        Загружать один и тот же документ повторно незачем: файл лежит в
        хранилище, и в новую базу знаний он добавляется ссылкой. Заново
        выполняется только индексация — у каждой базы свои параметры
        нарезки и своя коллекция векторов.
        """
        base = await self.get_base(knowledge_base_id)
        stored = await self._session.get(StoredFile, file_id)
        if stored is None:
            raise NotFound("Файл не найден")
        if stored.company_id != base.company_id:
            raise ValidationError("Файл принадлежит другому владельцу")

        duplicate = await self._session.execute(
            select(Document).where(
                Document.knowledge_base_id == knowledge_base_id, Document.file_id == file_id
            )
        )
        if duplicate.scalar_one_or_none() is not None:
            raise Conflict("Этот документ уже есть в базе знаний")

        if stored.purpose != FilePurpose.knowledge_document:
            # Проверка повторяет фильтр списка: список — это подсказка
            # интерфейсу, а запрет должен работать и на прямой вызов API.
            raise ValidationError(
                "Этот файл загружали не как документ базы знаний. "
                "Подключить можно только файлы, которые уже использовались "
                "с этой целью."
            )

        return await self.create_document(
            knowledge_base_id=knowledge_base_id,
            company_id=base.company_id,
            file_id=stored.id,
            title=title or stored.filename,
            checksum=stored.checksum,
        )

    async def reusable_files(
        self, *, company_id: UUID | None = None, limit: int = 200
    ) -> list[StoredFile]:
        """Файлы, которые можно подключить к базе знаний повторно.

        Предлагаются только файлы, загруженные как документы базы знаний.
        В том же хранилище лежат вложения переписки и аватарки агентов —
        документами они не являются, и место им не здесь. Назначение файла
        известно с момента загрузки (`StoredFile.purpose`) и не выводится
        задним числом из того, куда файл успели подключить.

        Владелец файла обязан совпадать с владельцем базы знаний, поэтому
        выборка идёт строго по `company_id` (пусто = файлы платформы).
        Сгенерированные системой файлы исключены: это результаты работы
        агентов, а не исходные документы.
        """
        owner = (
            StoredFile.company_id.is_(None)
            if company_id is None
            else StoredFile.company_id == company_id
        )
        rows = await self._session.execute(
            select(StoredFile)
            .where(
                owner,
                StoredFile.is_generated.is_(False),
                StoredFile.purpose == FilePurpose.knowledge_document,
            )
            .order_by(StoredFile.created_at.desc())
            .limit(min(limit, 500))
        )
        return list(rows.scalars())

    async def delete_document(self, document_id: UUID) -> None:
        """Удаляет документ и его векторы; сам файл остаётся в хранилище."""
        document = await self._session.get(Document, document_id)
        if document is None:
            raise NotFound("Документ не найден")

        base_id = document.knowledge_base_id
        await self._session.delete(document)
        await self._session.flush()
        await self._refresh_document_count(base_id)

    async def _refresh_document_count(self, knowledge_base_id: UUID) -> None:
        """Пересчитывает счётчик проиндексированных документов базы знаний."""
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
        await self._session.flush()
