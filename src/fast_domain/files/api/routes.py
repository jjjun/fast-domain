"""Routers for file uploads."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.exceptions import FileServiceError
from fast_domain.files import file_upload_service
from fast_domain.files.service import FileUploadService

router = APIRouter(dependencies=[Depends(get_current_user_with_role("admin"))])


@router.post("/files/upload")
async def upload_file(
    file: UploadFile = File(...),
    group: str | None = Form(None),
    service: FileUploadService = Depends(lambda: file_upload_service),
):
    """Upload a single file and return metadata."""

    try:
        return await service.upload_file(file, upload_kind="file", group=group)
    except (FileServiceError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
ROUTERS = (router,)

__all__ = ["ROUTERS", "router", "upload_file"]
