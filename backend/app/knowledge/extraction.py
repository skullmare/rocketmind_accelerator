"""Извлечение текста из загруженных документов.

Поддерживаются форматы, которые реально приносят бизнес-пользователи:
PDF, DOCX, XLSX/CSV, Markdown и обычный текст. Для каждого используется
проверенная библиотека, а не собственный парсер.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable

from app.core.errors import ValidationError
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_EXTRACTED_CHARS = 2_000_000


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            paragraphs.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(paragraphs)


def _extract_xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    for sheet in workbook.worksheets:
        lines.append(f"## Лист: {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            values = [str(value) for value in row if value is not None]
            if values:
                lines.append(" | ".join(values))
    workbook.close()
    return "\n".join(lines)


def _extract_csv(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text))
    return "\n".join(" | ".join(row) for row in reader)


def _extract_plain(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


#: MIME-тип → извлекатель текста.
EXTRACTORS: dict[str, Callable[[bytes], str]] = {
    "application/pdf": _extract_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": _extract_docx,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": _extract_xlsx,
    "text/csv": _extract_csv,
    "text/plain": _extract_plain,
    "text/markdown": _extract_plain,
    "application/json": _extract_plain,
}


def extract_text(data: bytes, content_type: str) -> str:
    """Извлекает текст из файла указанного типа."""
    extractor = EXTRACTORS.get(content_type)
    if extractor is None:
        raise ValidationError(f"Формат {content_type} не поддерживается для индексации")

    try:
        text = extractor(data)
    except Exception as exc:  # битый файл не должен ронять воркер
        log.warning("text_extraction_failed", content_type=content_type, error=str(exc))
        raise ValidationError("Не удалось прочитать содержимое документа") from exc

    if not text.strip():
        raise ValidationError("Документ не содержит извлекаемого текста")
    return text[:MAX_EXTRACTED_CHARS]
