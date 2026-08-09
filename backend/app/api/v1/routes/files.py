"""Маршруты работы с файлами."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, File, Form, Request, UploadFile, status

from app.api.deps import (
    AuditDep,
    CompanyAccessDep,
    FileRead,
    FileServiceDep,
    ProjectRead,
    SettingsDep,
    client_ip,
)
from app.core.errors import ValidationError
from app.db.models import CompanyRole, FilePurpose
from app.schemas.common import OkResponse
from app.schemas.files import FileDownloadOut, FileOut
from app.services.audit_service import AuditAction

router = APIRouter(tags=["files"])


@router.post(
    "/companies/{company_id}/files",
    response_model=FileOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_file(
    company_id: UUID,
    request: Request,
    access: CompanyAccessDep,
    files: FileServiceDep,
    audit: AuditDep,
    settings: SettingsDep,
    upload: UploadFile = File(...),
    project_id: UUID | None = Form(default=None),
) -> FileOut:
    """Загружает файл в хранилище компании.

    Тип файла определяется по содержимому, размер ограничен настройками.
    """
    access.require(CompanyRole.member)

    data = await upload.read()
    if len(data) > settings.max_upload_size_bytes:
        raise ValidationError(f"Файл больше допустимого размера ({settings.max_upload_size_mb} МБ)")

    stored = await files.upload(
        company_id=company_id,
        project_id=project_id,
        uploader=access.user,
        data=data,
        filename=upload.filename or "file",
        content_type=upload.content_type or "application/octet-stream",
        # Этим маршрутом пользуется чат: файл прикладывают к сообщению.
        purpose=FilePurpose.chat_attachment,
    )
    await audit.record(
        AuditAction.file_uploaded,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="file",
        target_id=stored.id,
        ip_address=client_ip(request),
        payload={"filename": stored.filename, "size_bytes": stored.size_bytes},
    )
    return FileOut.model_validate(stored)


@router.get("/companies/{company_id}/files", response_model=list[FileOut])
async def list_company_files(
    company_id: UUID, access: CompanyAccessDep, files: FileServiceDep
) -> list[FileOut]:
    """Файлы компании."""
    return [FileOut.model_validate(item) for item in await files.list_for_company(company_id)]


@router.get("/projects/{project_id}/files", response_model=list[FileOut])
async def list_project_files(context: ProjectRead, files: FileServiceDep) -> list[FileOut]:
    """Файлы проекта. Доступ проверяется через компанию-владельца."""
    project, _ = context
    return [FileOut.model_validate(item) for item in await files.list_for_project(project.id)]


@router.get("/files/{file_id}/download", response_model=FileDownloadOut)
async def download_file(
    request: Request,
    context: FileRead,
    files: FileServiceDep,
    audit: AuditDep,
    settings: SettingsDep,
) -> FileDownloadOut:
    """Выдаёт временную ссылку на скачивание.

    Ссылка живёт минуты и содержит подпись — постоянных публичных URL нет.
    """
    stored, access = context
    url = await files.download_url(stored)
    await audit.record(
        AuditAction.file_downloaded,
        actor_user_id=access.user.id,
        company_id=stored.company_id,
        target_type="file",
        target_id=stored.id,
        ip_address=client_ip(request),
    )
    return FileDownloadOut(
        url=url, filename=stored.filename, expires_in=settings.s3_presigned_ttl_seconds
    )


@router.delete("/files/{file_id}", response_model=OkResponse)
async def delete_file(
    request: Request, context: FileRead, files: FileServiceDep, audit: AuditDep
) -> OkResponse:
    """Удаляет файл из хранилища."""
    stored, access = context
    access.require(CompanyRole.member)

    await audit.record(
        AuditAction.file_deleted,
        actor_user_id=access.user.id,
        company_id=stored.company_id,
        target_type="file",
        target_id=stored.id,
        ip_address=client_ip(request),
        payload={"filename": stored.filename},
    )
    await files.delete(stored)
    return OkResponse(message="Файл удалён")
