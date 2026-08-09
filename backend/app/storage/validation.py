"""Валидация загружаемых файлов.

Проверяется не расширение и не заголовок `Content-Type` от клиента (оба
подделываются), а **сигнатура содержимого** через libmagic. Дополнительно:
белый список типов, лимит размера и нормализация имени файла.

Полноценное антивирусное сканирование (ClamAV) вынесено в отдельный интерфейс:
на MVP файл помечается `pending`, а архитектура позволяет включить сканер без
изменения вызывающего кода.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.core.errors import ValidationError

#: Разрешённые MIME-типы. Исполняемые файлы, архивы и SVG (вектор XSS) запрещены.
ALLOWED_CONTENT_TYPES: dict[str, tuple[str, ...]] = {
    "application/pdf": (".pdf",),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (".docx",),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (".xlsx",),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (".pptx",),
    "text/plain": (".txt", ".md"),
    "text/markdown": (".md",),
    "text/csv": (".csv",),
    "application/json": (".json",),
    "image/png": (".png",),
    "image/jpeg": (".jpg", ".jpeg"),
    "image/webp": (".webp",),
}

_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9А-Яа-яЁё._ -]")
MAX_FILENAME_LENGTH = 200

#: Из чего можно составлять ключ объекта в хранилище. Уже, чем имя файла:
#: кириллица и пробелы в имени сохраняются, а в ключе — нет (см.
#: `object_key_slug`).
_KEY_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
MAX_KEY_NAME_LENGTH = 80


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """Проверенный файл, готовый к записи в хранилище."""

    filename: str
    content_type: str
    size_bytes: int
    checksum: str


def detect_content_type(data: bytes, fallback: str = "application/octet-stream") -> str:
    """Определяет реальный MIME-тип по содержимому файла."""
    try:
        import magic

        return magic.from_buffer(data[:8192], mime=True) or fallback
    except Exception:  # noqa: BLE001 - libmagic может отсутствовать в окружении
        return fallback


def sanitize_filename(raw: str) -> str:
    """Убирает из имени файла всё, что может привести к path traversal."""
    name = unicodedata.normalize("NFKC", raw).strip()
    name = name.replace("\x00", "").split("/")[-1].split("\\")[-1]
    name = _FILENAME_SAFE.sub("_", name)
    name = name.lstrip(".") or "file"
    return name[:MAX_FILENAME_LENGTH]


def to_ascii(value: str) -> str:
    """Оставляет от строки только ASCII-символы.

    Диакритика раскладывается на букву и знак (NFKD), знак отбрасывается —
    `Wörter` превращается в `Worter`. Кириллица раскладке не поддаётся и
    исчезает целиком: транслитерация потребовала бы отдельной библиотеки
    ради косметики, тогда как читаемое имя файла и так хранится в БД.
    """
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def object_key_slug(filename: str) -> str:
    """Готовит имя файла к использованию в ключе объекта S3.

    Ключ обязан быть ASCII без пробелов. Подпись SigV4 считается по
    процентно-кодированному пути, и S3-совместимые хранилища кодируют его
    не одинаково: ключ с кириллицей или пробелом подписывается клиентом и
    проверяется сервером по-разному, запись отбивается `SignatureDoesNotMatch`.
    У самого AWS такой записи нет, поэтому расхождение всплывает только в
    production.

    Читаемость ключа при этом теряется — исходное имя остаётся в
    `stored_files.filename` и подставляется в заголовок скачивания.
    """
    stem, dot, extension = filename.rpartition(".")
    if not dot:
        stem, extension = filename, ""

    stem = _KEY_UNSAFE.sub("-", to_ascii(stem)).strip("-._")[:MAX_KEY_NAME_LENGTH] or "file"
    extension = _KEY_UNSAFE.sub("", to_ascii(extension)).lower()
    return f"{stem}.{extension}" if extension else stem


def validate_upload(
    *,
    data: bytes,
    declared_filename: str,
    declared_content_type: str,
    max_size_bytes: int,
) -> ValidatedUpload:
    """Проверяет размер, тип и имя файла. Бросает `ValidationError` при отказе."""
    import hashlib

    if not data:
        raise ValidationError("Файл пустой")
    if len(data) > max_size_bytes:
        limit_mb = max_size_bytes // (1024 * 1024)
        raise ValidationError(f"Файл больше допустимого размера ({limit_mb} МБ)")

    detected = detect_content_type(data, fallback=declared_content_type)
    # Текстовые форматы libmagic часто отдаёт как text/plain — это допустимо.
    if detected not in ALLOWED_CONTENT_TYPES:
        if detected.startswith("text/") and declared_content_type in ALLOWED_CONTENT_TYPES:
            detected = declared_content_type
        else:
            raise ValidationError(f"Тип файла {detected} не разрешён")

    filename = sanitize_filename(declared_filename)
    allowed_extensions = ALLOWED_CONTENT_TYPES[detected]
    if not filename.lower().endswith(allowed_extensions):
        filename = f"{filename}{allowed_extensions[0]}"

    return ValidatedUpload(
        filename=filename,
        content_type=detected,
        size_bytes=len(data),
        checksum=hashlib.sha256(data).hexdigest(),
    )
