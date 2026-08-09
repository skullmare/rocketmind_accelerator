"""Тесты файлов платформы и отдачи DTO после UPDATE.

Каждый тест закрывает конкретный сбой из журнала эксплуатации.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import NotFound
from app.db.models import Agent, Document, StoredFile, Subscription
from app.services.access import AccessService
from app.storage.s3 import UploadTarget

# --- Ключи объектов в хранилище ---------------------------------------------


def test_company_file_key_starts_with_company_prefix() -> None:
    company_id = uuid.uuid4()
    key = UploadTarget(company_id=company_id, project_id=None, filename="a.pdf").build_key()
    assert key.startswith(f"companies/{company_id}/uploads/")


def test_platform_file_key_is_outside_company_prefix() -> None:
    """Документ глобальной базы знаний не принадлежит ни одной компании.

    Регрессия: вместо компании подставлялся id администратора, и загрузка
    падала на внешнем ключе `fk_subscriptions_company_id_companies`.
    """
    key = UploadTarget(company_id=None, project_id=None, filename="a.pdf").build_key()
    assert key.startswith("platform/uploads/")
    assert not key.startswith("companies/")


def test_platform_file_column_allows_null() -> None:
    assert StoredFile.__table__.c.company_id.nullable is True
    assert Document.__table__.c.company_id.nullable is True


# --- Доступ к файлам --------------------------------------------------------


class _SessionStub:
    """Минимальная сессия: `AccessService.file_access` вызывает только `get`."""

    def __init__(self, stored: StoredFile) -> None:
        self._stored = stored

    async def get(self, model: type, entity_id: uuid.UUID) -> StoredFile:
        return self._stored


async def test_platform_file_is_not_reachable_through_company_routes() -> None:
    """Файл платформы не принадлежит компании, значит доступа к нему нет.

    Иначе NULL в `company_id` открыл бы файл любому участнику любой компании.
    """
    stored = StoredFile(id=uuid.uuid4(), company_id=None)
    access = AccessService(_SessionStub(stored))  # type: ignore[arg-type]

    with pytest.raises(NotFound):
        await access.file_access(user=None, file_id=stored.id)  # type: ignore[arg-type]


# --- Ответ после UPDATE -----------------------------------------------------


@pytest.mark.parametrize("model", [Agent, StoredFile, Document, Subscription])
def test_models_fetch_server_generated_values_eagerly(model: type) -> None:
    """`updated_at` считает БД, и значение забирается сразу через RETURNING.

    Регрессия: после PATCH атрибут оставался «просроченным», и сборка DTO
    ответа падала с MissingGreenlet — правка агента возвращала 500, хотя
    сохранялась.
    """
    assert model.__mapper__.eager_defaults is True
