"""Тесты файлов платформы и отдачи DTO после UPDATE.

Каждый тест закрывает конкретный сбой из журнала эксплуатации.
"""

from __future__ import annotations

import uuid
from urllib.parse import unquote

import pytest

from app.core.errors import NotFound
from app.db.models import Agent, CompanyBalance, Document, StoredFile
from app.services.access import AccessService
from app.storage.s3 import UploadTarget, _content_disposition, _header_safe_metadata

# --- Ключи объектов в хранилище ---------------------------------------------


def test_company_file_key_starts_with_company_prefix() -> None:
    company_id = uuid.uuid4()
    key = UploadTarget(company_id=company_id, project_id=None, filename="a.pdf").build_key()
    assert key.startswith(f"companies/{company_id}/uploads/")


def test_platform_file_key_is_outside_company_prefix() -> None:
    """Документ глобальной базы знаний не принадлежит ни одной компании.

    Регрессия: вместо компании подставлялся id администратора, и загрузка
    падала на внешнем ключе компании.
    """
    key = UploadTarget(company_id=None, project_id=None, filename="a.pdf").build_key()
    assert key.startswith("platform/uploads/")
    assert not key.startswith("companies/")


def test_object_key_is_ascii_without_spaces() -> None:
    """Ключ объекта не содержит кириллицы и пробелов.

    Регрессия production: имя файла попадало в ключ как есть, а имена с
    кириллицей и пробелами разрешены. Ключ участвует в подписи SigV4, и
    хранилище кодировало его иначе, чем клиент, — загрузка аватарки агента
    отбивалась ошибкой хранилища и превращалась в 502. Прямая запись объекта
    с ASCII-ключом при этом проходила, из-за чего сбой выглядел необъяснимым.
    """
    key = UploadTarget(company_id=None, project_id=None, filename="Алекс анфас.png").build_key()

    assert key.isascii()
    assert " " not in key
    assert key.endswith(".png")


def test_object_key_keeps_latin_name_readable() -> None:
    key = UploadTarget(company_id=None, project_id=None, filename="Q3 report.pdf").build_key()

    assert key.endswith("_Q3-report.pdf")


def test_content_disposition_carries_utf8_filename() -> None:
    """Имя с кириллицей уходит в заголовок скачивания по RFC 6266.

    Сырое имя в `filename=` хранилище отдаёт байтами, которые не кодируются
    latin-1: браузер показывает нечитаемое имя, а часть хранилищ отвергает
    подписанный параметр целиком.
    """
    disposition = _content_disposition("Отчёт за квартал.pdf")

    assert disposition.isascii()
    assert "filename*=UTF-8''" in disposition
    assert unquote(disposition.split("filename*=UTF-8''")[1]) == "Отчёт за квартал.pdf"


def test_metadata_names_have_no_underscores() -> None:
    """Имена метаданных не содержат подчёркиваний.

    Регрессия production: метаданные уходят заголовками `x-amz-meta-<имя>` и
    входят в подпись SigV4. Timeweb нормализует подчёркивание в имени, подпись
    не сходится, и загрузка любого файла отбивалась `SignatureDoesNotMatch` —
    та же запись без метаданных проходила.
    """
    safe = _header_safe_metadata({"company_id": "platform", "uploader": "u-1"})

    assert safe == {"company-id": "platform", "uploader": "u-1"}
    assert all("_" not in name for name in safe)


def test_metadata_accepts_absence() -> None:
    assert _header_safe_metadata(None) == {}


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


@pytest.mark.parametrize("model", [Agent, StoredFile, Document, CompanyBalance])
def test_models_fetch_server_generated_values_eagerly(model: type) -> None:
    """`updated_at` считает БД, и значение забирается сразу через RETURNING.

    Регрессия: после PATCH атрибут оставался «просроченным», и сборка DTO
    ответа падала с MissingGreenlet — правка агента возвращала 500, хотя
    сохранялась.
    """
    assert model.__mapper__.eager_defaults is True
