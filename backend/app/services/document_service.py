"""Формирование документов-артефактов (PDF, Markdown).

Агент возвращает Markdown — формат, в котором языковые модели работают
надёжнее всего. Дальше он превращается в PDF: Markdown → HTML → PDF через
WeasyPrint. Выбор обоснован тем, что WeasyPrint умеет верстать по CSS
(колонтитулы, разрывы страниц, таблицы) и корректно работает с кириллицей,
не требуя внешнего браузера, как wkhtmltopdf.

Содержимое документа приходит от модели, поэтому HTML экранируется, а сам
Markdown рендерится с отключёнными «сырыми» HTML-вставками — иначе документ
стал бы вектором внедрения произвольной разметки.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import FilePurpose, FileScanStatus, StoredFile
from app.storage.s3 import S3Storage, UploadTarget
from app.storage.validation import sanitize_filename

log = get_logger(__name__)

PDF_STYLESHEET = """
@page {
    size: A4;
    margin: 20mm 18mm 22mm 18mm;
    @bottom-center {
        content: counter(page) " / " counter(pages);
        font-size: 9pt;
        color: #666;
    }
}
body {
    font-family: "DejaVu Sans", "Liberation Sans", sans-serif;
    font-size: 10.5pt;
    line-height: 1.55;
    color: #111;
}
h1 { font-size: 20pt; margin: 0 0 4mm; border-bottom: 3px solid #ffcc00; padding-bottom: 3mm; }
h2 { font-size: 14pt; margin: 8mm 0 3mm; color: #111; }
h3 { font-size: 11.5pt; margin: 6mm 0 2mm; color: #333; }
p  { margin: 0 0 3mm; }
ul, ol { margin: 0 0 3mm 5mm; padding: 0; }
li { margin-bottom: 1.5mm; }
table { width: 100%; border-collapse: collapse; margin: 4mm 0; font-size: 9.5pt; }
th { background: #f5f5f5; text-align: left; }
th, td { border: 1px solid #ddd; padding: 2mm 3mm; vertical-align: top; }
code { background: #f5f5f5; padding: 0.5mm 1mm; font-family: "DejaVu Sans Mono", monospace; }
blockquote { margin: 3mm 0; padding-left: 4mm; border-left: 3px solid #ffcc00; color: #444; }
.doc-meta { color: #777; font-size: 9pt; margin-bottom: 6mm; }
"""


@dataclass(frozen=True, slots=True)
class DocumentArtifact:
    """Созданный документ."""

    file_id: UUID
    title: str
    kind: str
    size_bytes: int

    def to_event_payload(self, download_url: str) -> dict[str, object]:
        return {
            "artifact_id": str(self.file_id),
            "kind": self.kind,
            "title": self.title,
            "download_url": download_url,
            "size_bytes": self.size_bytes,
        }


class DocumentService:
    """Создание документов и сохранение их в хранилище."""

    def __init__(self, session: AsyncSession, storage: S3Storage, settings: Settings) -> None:
        self._session = session
        self._storage = storage
        self._settings = settings

    async def create(
        self,
        *,
        company_id: UUID,
        project_id: UUID,
        run_id: UUID | None,
        title: str,
        markdown: str,
        kind: str = "pdf",
    ) -> tuple[DocumentArtifact, str]:
        """Создаёт документ и возвращает артефакт со временной ссылкой."""
        safe_title = title.strip()[:200] or "Документ"

        if kind == "markdown":
            data = markdown.encode("utf-8")
            content_type = "text/markdown"
            extension = "md"
        else:
            data = await self._render_pdf(safe_title, markdown)
            content_type = "application/pdf"
            extension = "pdf"

        filename = f"{sanitize_filename(safe_title)}.{extension}"
        key = UploadTarget(
            company_id=company_id,
            project_id=project_id,
            filename=filename,
            kind="documents",
        ).build_key()

        await self._storage.upload(
            key=key,
            data=data,
            content_type=content_type,
            metadata={"company_id": str(company_id), "generated": "true"},
        )

        stored = StoredFile(
            company_id=company_id,
            project_id=project_id,
            run_id=run_id,
            bucket=self._storage.bucket,
            object_key=key,
            filename=filename,
            content_type=content_type,
            size_bytes=len(data),
            scan_status=FileScanStatus.clean,
            is_generated=True,
            purpose=FilePurpose.generated,
            file_metadata={"title": safe_title, "kind": extension},
        )
        self._session.add(stored)
        await self._session.flush()

        url = await self._storage.presigned_download_url(key, filename=filename)
        artifact = DocumentArtifact(
            file_id=stored.id, title=safe_title, kind=extension, size_bytes=len(data)
        )
        log.info("document_created", file_id=str(stored.id), kind=extension, size=len(data))
        return artifact, url

    async def _render_pdf(self, title: str, markdown_text: str) -> bytes:
        """Рендерит PDF. Тяжёлая операция вынесена в пул потоков."""
        return await asyncio.get_running_loop().run_in_executor(
            None, self._render_pdf_sync, title, markdown_text
        )

    def _render_pdf_sync(self, title: str, markdown_text: str) -> bytes:
        import html as html_lib

        import markdown as markdown_lib
        from weasyprint import CSS, HTML

        # `safe_mode` в markdown устарел, поэтому сырой HTML не рендерим:
        # экранируем его до преобразования.
        escaped = markdown_text.replace("<", "&lt;").replace(">", "&gt;")
        body = markdown_lib.markdown(
            escaped, extensions=["tables", "fenced_code", "sane_lists", "nl2br"]
        )
        generated_at = datetime.now(UTC).strftime("%d.%m.%Y")

        document = (
            "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
            f"<title>{html_lib.escape(title)}</title></head><body>"
            f"<h1>{html_lib.escape(title)}</h1>"
            f"<div class='doc-meta'>R-Accelerator · {generated_at}</div>"
            f"{body}</body></html>"
        )
        return HTML(string=document).write_pdf(stylesheets=[CSS(string=PDF_STYLESHEET)])
