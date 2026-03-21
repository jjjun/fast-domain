"""File management utilities for fast-domain."""

from __future__ import annotations

from .config import FileConfig

__all__ = ["FileConfig", "FileUploadService", "file_upload_service"]


def __getattr__(name: str):
    if name in {"FileUploadService", "file_upload_service"}:
        from .service import FileUploadService, file_upload_service

        exports = {
            "FileUploadService": FileUploadService,
            "file_upload_service": file_upload_service,
        }
        return exports[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
