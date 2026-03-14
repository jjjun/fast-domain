"""File upload service."""
from __future__ import annotations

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

    def validate_file(self, file: UploadFile) -> None:
        if not file.filename:
            raise MissingFilenameError()

        file_ext = Path(file.filename).suffix.lower()
        if file_ext not in self.settings.allowed_extensions:
            raise InvalidFileExtensionError(file_ext, self.settings.allowed_extensions)

        mime_type, _ = mimetypes.guess_type(file.filename)
        if mime_type and mime_type not in self.settings.allowed_mime_types:
            raise InvalidMimeTypeError(mime_type)

    def generate_safe_filename(self, original_filename: str, category: str = "general") -> str:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = str(uuid.uuid4())[:8]
        file_ext = Path(original_filename).suffix.lower()
        safe_category = category.replace("/", "_")
        return f"{safe_category}_{timestamp}_{unique_id}{file_ext}"

    def get_upload_path(self, category: str, filename: str) -> Path:
        category_base_dir = self.settings.get_category_dir(
            data_path=fast_domain_config.data_path,
            category=category,
        )

        if "/" in category:
            parts = category.split("/")
            sub_path = "/".join(parts[1:])
            upload_dir = category_base_dir / sub_path
        else:
            upload_dir = category_base_dir

        upload_dir.mkdir(parents=True, exist_ok=True)
        return upload_dir / filename

    def get_relative_path(self, absolute_path: Path) -> str:
        try:
            relative_path = absolute_path.relative_to(self.get_base_upload_dir())
            return str(relative_path).replace("\\", "/")
        except ValueError:
            return str(absolute_path.name)

    async def save_file(self, file: UploadFile, file_path: Path) -> Dict[str, Any]:
        contents = await file.read()

        if len(contents) > self.settings.max_file_size:
            raise FileSizeExceededError(len(contents), self.settings.max_file_size)

        self.storage.save(file_path, contents)
        mime_type, _ = mimetypes.guess_type(file.filename)
        relative_path = self.get_relative_path(file_path)

        return {
            "file_path": str(file_path),
            "relative_path": relative_path,
            "original_filename": file.filename,
            "file_size": len(contents),
            "mime_type": mime_type,
            "file_extension": file_path.suffix.lower(),
        }

    async def upload_file(
        self,
        file: Union[UploadFile, bytes],
        category: str = "general",
        custom_filename: Optional[str] = None,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        if isinstance(file, (UploadFile, StarletteUploadFile)):
            self.validate_file(file)

            safe_filename = custom_filename or self.generate_safe_filename(
                file.filename,
                category.replace("/", "_"),
            )
            file_path = self.get_upload_path(category, safe_filename)
            return await self.save_file(file, file_path)

        if isinstance(file, bytes):
            if not filename:
                raise ValueError("filename is required when file is bytes")

            if len(file) > self.settings.max_file_size:
                raise FileSizeExceededError(len(file), self.settings.max_file_size)

            safe_filename = custom_filename or self.generate_safe_filename(
                filename,
                category.replace("/", "_"),
            )
            file_path = self.get_upload_path(category, safe_filename)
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
        try:
            path = Path(file_path)
            if not path.is_absolute():
                cleaned_path = str(path).replace("\\", "/").lstrip("/")
                base_upload_dir = self.get_base_upload_dir()
                uploads_prefix = f"{base_upload_dir.name}/"
                if cleaned_path.startswith(uploads_prefix):
                    cleaned_path = cleaned_path[len(uploads_prefix) :]
                path = base_upload_dir / cleaned_path

            return self.storage.delete(path)
        except Exception:
            return False

    def get_resource_type_from_mime(self, mime_type: str) -> str:
        if mime_type:
            if mime_type.startswith("image/"):
                return "image"
            if mime_type.startswith("video/"):
                return "video"
            if mime_type.startswith("audio/"):
                return "audio"
            if mime_type == "application/pdf":
                return "document"
        return "file"


file_upload_service = FileUploadService()

__all__ = ["FileUploadService", "file_upload_service"]
