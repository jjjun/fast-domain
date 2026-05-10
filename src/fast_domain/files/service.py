"""File upload service."""
from __future__ import annotations

import logging
import mimetypes
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Union

from fastapi import UploadFile
from starlette.datastructures import UploadFile as StarletteUploadFile

from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import (
    FileSizeExceededError,
    InvalidFileExtensionError,
    InvalidMimeTypeError,
    MissingFilenameError,
)
from fast_domain.files.storage.base import Storage
from fast_domain.files.storage.local import LocalStorage

logger = logging.getLogger(__name__)


class FileUploadService:
    """Validate, store, and delete uploaded files."""

    def __init__(self, storage: Storage | None = None):
        self.storage = storage or LocalStorage()

    @property
    def settings(self):
        return fast_domain_config.files

    def get_base_upload_dir(self) -> Path:
        upload_path = self.settings.resolve_upload_path(fast_domain_config.data_path)
        if upload_path is None:
            raise ValueError("Upload path is not configured")
        return Path(upload_path)

    def get_upload_dir(self, *, upload_kind: str, group: str | None = None) -> Path:
        return self.settings.get_upload_dir(
            fast_domain_config.data_path,
            upload_kind=upload_kind,
            group=group,
        )

    def validate_file(self, file: UploadFile) -> None:
        self.validate_file_metadata(
            filename=file.filename,
            content_type=getattr(file, "content_type", None),
        )

    def validate_file_metadata(
        self,
        *,
        filename: str | None,
        content_type: str | None = None,
    ) -> None:
        if not filename:
            raise MissingFilenameError()

        file_ext = Path(filename).suffix.lower()
        if file_ext not in self.settings.allowed_extensions:
            raise InvalidFileExtensionError(file_ext, self.settings.allowed_extensions)

        mime_type = content_type
        if mime_type is None:
            mime_type, _ = mimetypes.guess_type(filename)
        if mime_type and mime_type not in self.settings.allowed_mime_types:
            raise InvalidMimeTypeError(mime_type)

    def generate_safe_filename(self, original_filename: str, prefix: str = "general") -> str:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = str(uuid.uuid4())[:8]
        file_ext = Path(original_filename).suffix.lower()
        safe_prefix = prefix.replace("/", "_")
        return f"{safe_prefix}_{timestamp}_{unique_id}{file_ext}"

    def get_upload_path(self, *, upload_kind: str, group: str | None, filename: str) -> Path:
        upload_dir = self.get_upload_dir(upload_kind=upload_kind, group=group)
        upload_dir.mkdir(parents=True, exist_ok=True)
        return upload_dir / filename

    def get_relative_path(self, absolute_path: Path) -> str:
        try:
            relative_path = absolute_path.relative_to(self.get_base_upload_dir())
            return str(relative_path).replace("\\", "/")
        except ValueError:
            return str(absolute_path.name)

    async def save_file(self, file: UploadFile, file_path: Path) -> Dict[str, Any]:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        total_size = 0
        try:
            with open(file_path, "wb") as f:
                while chunk := await file.read(1024 * 1024):
                    total_size += len(chunk)
                    if total_size > self.settings.max_file_size:
                        raise FileSizeExceededError(total_size, self.settings.max_file_size)
                    f.write(chunk)
        except Exception:
            if file_path.exists():
                file_path.unlink()
            raise

        mime_type, _ = mimetypes.guess_type(file.filename)
        relative_path = self.get_relative_path(file_path)

        return {
            "file_path": str(file_path),
            "relative_path": relative_path,
            "original_filename": file.filename,
            "file_size": total_size,
            "mime_type": mime_type,
            "file_extension": file_path.suffix.lower(),
        }

    async def upload_file(
        self,
        file: Union[UploadFile, bytes],
        *,
        upload_kind: str = "file",
        group: str | None = None,
        custom_filename: Optional[str] = None,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_kind = self.settings.normalize_upload_kind(upload_kind)
        normalized_group = self.settings.normalize_group(group)
        filename_prefix = f"{self.settings.get_upload_dirname(normalized_kind)}_{normalized_group}"

        if isinstance(file, (UploadFile, StarletteUploadFile)):
            self.validate_file(file)

            safe_filename = custom_filename or self.generate_safe_filename(
                file.filename,
                filename_prefix,
            )
            file_path = self.get_upload_path(
                upload_kind=normalized_kind,
                group=normalized_group,
                filename=safe_filename,
            )
            return await self.save_file(file, file_path)

        if isinstance(file, bytes):
            if not filename:
                raise ValueError("filename is required when file is bytes")

            self.validate_file_metadata(filename=filename, content_type=content_type)

            if len(file) > self.settings.max_file_size:
                raise FileSizeExceededError(len(file), self.settings.max_file_size)

            safe_filename = custom_filename or self.generate_safe_filename(
                filename,
                filename_prefix,
            )
            file_path = self.get_upload_path(
                upload_kind=normalized_kind,
                group=normalized_group,
                filename=safe_filename,
            )
            self.storage.save(file_path, file)

            if content_type is None:
                content_type, _ = mimetypes.guess_type(filename)

            relative_path = self.get_relative_path(file_path)
            return {
                "file_path": str(file_path),
                "relative_path": relative_path,
                "original_filename": filename,
                "file_size": len(file),
                "mime_type": content_type,
                "file_extension": file_path.suffix.lower(),
            }

        raise TypeError(
            f"Unsupported file type: {type(file).__name__} from module {type(file).__module__}. "
            "Expected UploadFile (fastapi.UploadFile or starlette.datastructures.UploadFile) or bytes."
        )

    def delete_file(self, file_path: str) -> bool:
        path = self.settings.resolve_storage_path(fast_domain_config.data_path, file_path)

        try:
            return self.storage.delete(path)
        except FileNotFoundError:
            return False
        except OSError:
            logger.exception("Failed to delete file: %s", path)
            return False


file_upload_service = FileUploadService()

__all__ = ["FileUploadService", "file_upload_service"]
