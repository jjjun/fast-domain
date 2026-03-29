"""Routers for file delivery and uploads."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.config import config as fast_domain_config
from fast_domain.files import file_upload_service
from fast_domain.files.service import FileUploadService

router = APIRouter(dependencies=[Depends(get_current_user_with_role("admin"))])


@router.post("/files/upload")
async def upload_file(
    file: UploadFile = File(...),
    group: str = Form("general"),
    service: FileUploadService = Depends(lambda: file_upload_service),
):
    """Upload a single file and return metadata."""

    return await service.upload_file(file, upload_kind="file", group=group)


@router.get("/files/{file_path:path}")
async def serve_uploaded_file(file_path: str) -> FileResponse:
    """Serve files located under the configured uploads directory."""

    upload_root_str = fast_domain_config.files.resolve_upload_path(fast_domain_config.data_path)
    if upload_root_str is None:
        raise HTTPException(status_code=500, detail="Upload path is not configured")

    upload_root = Path(upload_root_str)
    safe_path = file_path.replace("..", "").lstrip("/").replace("\\", "/")
    full_path = upload_root / safe_path

    try:
        full_path.resolve().relative_to(upload_root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Access denied") from exc

    if not full_path.exists() or not full_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    headers = {
        "Cache-Control": "public, max-age=3600",
        "Vary": "Origin",
    }
    return FileResponse(full_path, headers=headers)


ROUTERS = (router,)

__all__ = ["ROUTERS", "router", "serve_uploaded_file", "upload_file"]
