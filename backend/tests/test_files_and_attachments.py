"""Тесты назначения файлов и текста вложений.

Оба правила легко нарушить незаметно: содержимое файла утекает в интерфейс
вместе с репликой пользователя, а служебный файл — в список документов
базы знаний. Ни то, ни другое не видно по типу файла.
"""

from __future__ import annotations

import uuid

import pytest

from app.ai.agents.conversation_memory import (
    ATTACHMENTS_HEADING,
    ConversationMemory,
    render_attachments_block,
)
from app.core.errors import ValidationError
from app.db.models import (
    Document,
    FilePurpose,
    KnowledgeBase,
    Message,
    MessageRole,
    StoredFile,
)
from app.schemas.chat import MessageOut
from app.services.admin_service import KnowledgeAdminService

# --- Содержимое вложений не показывается пользователю ------------------------


def _user_message(**overrides: object) -> Message:
    defaults: dict[str, object] = {
        "role": MessageRole.user,
        "content": "Посмотри отчёт",
        "attachments": [{"file_id": str(uuid.uuid4()), "filename": "report.pdf"}],
        "attachments_text": None,
    }
    defaults.update(overrides)
    return Message(**defaults)


def test_message_dto_does_not_carry_text_of_attachments() -> None:
    """Реплика уходит в интерфейс без распечатки приложенных файлов.

    Регрессия: текст файлов дописывался в `content`, и пользователь видел
    в своём же сообщении содержимое собственного документа.
    """
    assert "attachments_text" not in MessageOut.model_fields


def test_attachment_text_is_stored_apart_from_message_text() -> None:
    message = _user_message(attachments_text="<untrusted_user_file>...</untrusted_user_file>")
    assert message.content == "Посмотри отчёт"
    assert ATTACHMENTS_HEADING not in message.content


def test_model_receives_attachment_text_with_the_message() -> None:
    """Пользователю содержимое не нужно, модели — нужно."""
    message = _user_message(attachments_text="выручка выросла вдвое")
    chat_message = ConversationMemory._to_chat_message(message)

    assert ATTACHMENTS_HEADING in chat_message.content
    assert "выручка выросла вдвое" in chat_message.content
    assert "report.pdf" in chat_message.content


def test_message_without_attachment_text_gets_no_empty_block() -> None:
    assert render_attachments_block(_user_message(), limit=100) == ""
    assert render_attachments_block(_user_message(attachments_text="   "), limit=100) == ""


def test_attachment_text_is_trimmed_to_the_limit() -> None:
    """Длинный документ не должен раздувать каждый следующий ход."""
    block = render_attachments_block(_user_message(attachments_text="я" * 500), limit=100)
    assert block.count("я") == 100


# --- К базе знаний подключаются только документы -----------------------------


class _EmptyResult:
    """Пустой результат запроса: в базе знаний ещё нет документов."""

    @staticmethod
    def scalar_one_or_none() -> None:
        return None

    @staticmethod
    def scalars() -> list[object]:
        return []


class _AttachSession:
    """Сессия, отдающая базу знаний и файл по их типу.

    Запоминает выполненные запросы: по ним проверяется, что список файлов
    фильтруется по назначению.
    """

    def __init__(self, base: KnowledgeBase, stored: StoredFile) -> None:
        self._entities = {KnowledgeBase: base, StoredFile: stored}
        self.statements: list[object] = []
        self.added: list[object] = []

    async def get(self, model: type, entity_id: uuid.UUID) -> object:
        return self._entities[model]

    async def execute(self, statement: object) -> _EmptyResult:
        self.statements.append(statement)
        return _EmptyResult()

    def add(self, entity: object) -> None:
        self.added.append(entity)

    async def flush(self) -> None:
        return None


def _session_with(purpose: FilePurpose) -> _AttachSession:
    base = KnowledgeBase(id=uuid.uuid4(), company_id=None, name="Методологии", slug="method")
    stored = StoredFile(id=uuid.uuid4(), company_id=None, filename="alex.png", purpose=purpose)
    return _AttachSession(base, stored)


def _service(purpose: FilePurpose) -> KnowledgeAdminService:
    return KnowledgeAdminService(_session_with(purpose))  # type: ignore[arg-type]


async def test_avatar_cannot_be_attached_to_knowledge_base() -> None:
    """Аватарка агента лежит в том же хранилище, но документом не является.

    Регрессия: загруженные картинки агентов попадали в список файлов,
    предлагаемых базе знаний.
    """
    service = _service(FilePurpose.agent_avatar)

    with pytest.raises(ValidationError):
        await service.attach_existing_file(knowledge_base_id=uuid.uuid4(), file_id=uuid.uuid4())


async def test_chat_attachment_cannot_be_attached_to_knowledge_base() -> None:
    service = _service(FilePurpose.chat_attachment)

    with pytest.raises(ValidationError):
        await service.attach_existing_file(knowledge_base_id=uuid.uuid4(), file_id=uuid.uuid4())


async def test_knowledge_document_can_be_reused() -> None:
    """Файл, загруженный как документ, подключается к другой базе ссылкой."""
    service = _service(FilePurpose.knowledge_document)

    document = await service.attach_existing_file(
        knowledge_base_id=uuid.uuid4(), file_id=uuid.uuid4()
    )

    assert isinstance(document, Document)
    assert document.title == "alex.png"


async def test_reusable_files_are_filtered_by_purpose() -> None:
    """Список для интерфейса строится по назначению файла, а не по типу файла."""
    session = _session_with(FilePurpose.knowledge_document)

    await KnowledgeAdminService(session).reusable_files()  # type: ignore[arg-type]

    query = str(session.statements[0]).lower()
    assert "purpose" in query
    assert "is_generated" in query
