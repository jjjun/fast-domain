"""File upload service."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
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

_BINARY_MIME_BY_EXTENSION = {
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
    ".gif": {"image/gif"},
    ".webp": {"image/webp"},
    ".avif": {"image/avif"},
    ".mp4": {"video/mp4"},
    ".mov": {"video/quicktime"},
    ".webm": {"video/webm"},
    ".avi": {"video/x-msvideo"},
    ".mp3": {"audio/mpeg"},
    ".wav": {"audio/wav"},
    ".ogg": {"audio/ogg"},
    ".pdf": {"application/pdf"},
}


@dataclass
class StagedUpload:
    """A validated upload held in a temporary local file until it is committed."""

    path: Path
    filename: str
    content_type: str | None
    size: int
    content_hash: str
    header: bytes


def _write_chunk(path: Path, chunk: bytes) -> None:
    with path.open("ab") as handle:
        handle.write(chunk)


def _unlink(path: Path) -> None:
    path.unlink(missing_ok=True)


def _iso_ftyp_brands(data: bytes) -> set[bytes]:
    """Return major and compatible brands from an ISOBMFF ftyp box, if present."""
    if len(data) < 16 or data[4:8] != b"ftyp":
        return set()
    box_size = min(int.from_bytes(data[:4], "big"), len(data))
    brands = {data[8:12]}
    for i in range(16, box_size - 3, 4):
        brands.add(data[i : i + 4])
    return brands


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

    def validate_file(
        self,
        file: UploadFile,
        *,
        allowed_extensions: set[str] | None = None,
    ) -> None:
        self.validate_file_metadata(
            filename=file.filename,
            content_type=getattr(file, "content_type", None),
            allowed_extensions=allowed_extensions,
        )

    def validate_file_metadata(
        self,
        *,
        filename: str | None,
        content_type: str | None = None,
        allowed_extensions: set[str] | None = None,
    ) -> None:
        if not filename:
            raise MissingFilenameError()

        file_ext = Path(filename).suffix.lower()
        valid_extensions = (
            self.settings.allowed_extensions
            if allowed_extensions is None
            else allowed_extensions
        )
        if file_ext not in valid_extensions:
            raise InvalidFileExtensionError(file_ext, valid_extensions)

        mime_type = content_type
        if mime_type is None:
            mime_type, _ = mimetypes.guess_type(filename)
        if mime_type and mime_type not in self.settings.allowed_mime_types:
            raise InvalidMimeTypeError(mime_type)

    def detect_mime_from_header(self, data: bytes) -> str | None:
        """Return a high-confidence MIME guess from file header bytes."""
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif"
        if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            return "image/webp"
        if data.startswith(b"%PDF-"):
            return "application/pdf"
        if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WAVE":
            return "audio/wav"
        if data.startswith(b"OggS"):
            return "audio/ogg"
        if data.startswith(b"ID3") or (
            len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0
        ):
            return "audio/mpeg"
        if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"AVI ":
            return "video/x-msvideo"
        if data.startswith(b"\x1a\x45\xdf\xa3"):
            return "video/webm"
        if len(data) >= 12 and data[4:8] == b"ftyp":
            brands = _iso_ftyp_brands(data)
            if brands & {b"avif", b"avis"}:
                return "image/avif"
            return "video/quicktime" if data[8:12] == b"qt  " else "video/mp4"
        return None

    def validate_file_content(
        self,
        *,
        filename: str,
        content_type: str | None = None,
        data: bytes,
    ) -> None:
        """Validate high-confidence content signatures against file metadata."""
        file_ext = Path(filename).suffix.lower()
        detected_mime = self.detect_mime_from_header(data)
        expected_mimes = _BINARY_MIME_BY_EXTENSION.get(file_ext)

        if expected_mimes is not None and detected_mime not in expected_mimes:
            raise InvalidMimeTypeError(detected_mime or "application/octet-stream")

        if (
            detected_mime is not None
            and content_type is not None
            and content_type != detected_mime
        ):
            raise InvalidMimeTypeError(content_type)

        if file_ext in {".txt", ".md"} and b"\x00" in data:
            raise InvalidMimeTypeError("application/octet-stream")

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
        """Return the path relative to the upload root.

        Both sides are resolved so a symlinked ``data_path`` or ``upload_path``
        yields the same value as a plain one. A path outside the upload root
        raises ``ValueError`` because ``resolve_storage_path()`` cannot serve it.
        """
        base = self.get_base_upload_dir().resolve(strict=False)
        try:
            relative_path = absolute_path.resolve(strict=False).relative_to(base)
        except ValueError as exc:
            raise ValueError("stored path resolves outside upload root") from exc
        return str(relative_path).replace("\\", "/")

    async def stage_upload(
        self,
        file: UploadFile,
        *,
        upload_kind: str,
        group: str | None = None,
        max_size: int | None = None,
        allowed_extensions: set[str] | None = None,
        allowed_mime_types: set[str] | None = None,
        upload_validator: Callable[..., None] | None = None,
    ) -> StagedUpload:
        """Read an upload once into a bounded temporary file and hash it."""
        if upload_validator is None:
            self.validate_file(file, allowed_extensions=allowed_extensions)
        else:
            upload_validator(
                filename=file.filename,
                content_type=getattr(file, "content_type", None),
                data=None,
            )
        normalized_kind = self.settings.normalize_upload_kind(upload_kind)
        normalized_group = self.settings.normalize_group(group)
        limit = self.settings.max_file_size if max_size is None else max_size
        upload_dir = self.get_upload_dir(upload_kind=normalized_kind, group=normalized_group)
        await asyncio.to_thread(upload_dir.mkdir, parents=True, exist_ok=True)
        staged_path = upload_dir / f".{uuid.uuid4().hex}.upload"
        hasher = hashlib.sha256()
        total_size = 0
        header = b""
        try:
            while chunk := await file.read(1024 * 1024):
                total_size += len(chunk)
                if total_size > limit:
                    raise FileSizeExceededError(total_size, limit)
                if len(header) < 4096:
                    header += chunk[: 4096 - len(header)]
                hasher.update(chunk)
                await asyncio.to_thread(_write_chunk, staged_path, chunk)
            if upload_validator is None:
                self.validate_file_content(
                    filename=file.filename,
                    content_type=getattr(file, "content_type", None),
                    data=header,
                )
                detected_mime = self.detect_mime_from_header(header)
                if allowed_mime_types is not None and detected_mime not in allowed_mime_types:
                    raise InvalidMimeTypeError(detected_mime or "application/octet-stream")
            else:
                upload_validator(
                    filename=file.filename,
                    content_type=getattr(file, "content_type", None),
                    data=header,
                )
            return StagedUpload(
                path=staged_path,
                filename=file.filename,
                content_type=getattr(file, "content_type", None),
                size=total_size,
                content_hash=hasher.hexdigest(),
                header=header,
            )
        except BaseException:
            await asyncio.to_thread(_unlink, staged_path)
            raise

    async def commit_staged_upload(
        self,
        staged: StagedUpload,
        *,
        upload_kind: str,
        group: str | None = None,
        filename: str | None = None,
    ) -> Dict[str, Any]:
        """Atomically move a staged upload into its final storage location."""
        normalized_kind = self.settings.normalize_upload_kind(upload_kind)
        normalized_group = self.settings.normalize_group(group)
        filename_prefix = f"{self.settings.get_upload_dirname(normalized_kind)}_{normalized_group}"
        safe_filename = filename or self.generate_safe_filename(staged.filename, filename_prefix)
        if Path(safe_filename).name != safe_filename:
            raise ValueError("filename must not contain a path")
        upload_dir = self.get_upload_dir(upload_kind=normalized_kind, group=normalized_group)
        await asyncio.to_thread(upload_dir.mkdir, parents=True, exist_ok=True)
        final_path = upload_dir / safe_filename
        try:
            relative_path = self.get_relative_path(final_path)
            await asyncio.to_thread(os.replace, staged.path, final_path)
        except BaseException:
            await asyncio.to_thread(_unlink, staged.path)
            raise
        mime_type, _ = mimetypes.guess_type(staged.filename)
        return {
            "file_path": str(final_path),
            "relative_path": relative_path,
            "original_filename": staged.filename,
            "file_size": staged.size,
            "mime_type": mime_type,
            "file_extension": final_path.suffix.lower(),
        }

    async def discard_staged_upload(self, staged: StagedUpload) -> None:
        await asyncio.to_thread(_unlink, staged.path)

    async def save_file(self, file: UploadFile, file_path: Path) -> Dict[str, Any]:
        relative_path = self.get_relative_path(file_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        total_size = 0
        content_checked = False
        try:
            with open(file_path, "wb") as f:
                while chunk := await file.read(1024 * 1024):
                    total_size += len(chunk)
                    if total_size > self.settings.max_file_size:
                        raise FileSizeExceededError(total_size, self.settings.max_file_size)
                    if not content_checked:
                        self.validate_file_content(
                            filename=file.filename,
                            content_type=getattr(file, "content_type", None),
                            data=chunk,
                        )
                        content_checked = True
                    f.write(chunk)
        except Exception:
            if file_path.exists():
                file_path.unlink()
            raise

        mime_type, _ = mimetypes.guess_type(file.filename)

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
            if custom_filename and Path(custom_filename).name != custom_filename:
                raise ValueError("custom_filename must not contain a path")
            staged = await self.stage_upload(
                file,
                upload_kind=normalized_kind,
                group=normalized_group,
            )
            return await self.commit_staged_upload(
                staged,
                upload_kind=normalized_kind,
                group=normalized_group,
                filename=custom_filename,
            )

        if isinstance(file, bytes):
            if not filename:
                raise ValueError("filename is required when file is bytes")

            self.validate_file_metadata(filename=filename, content_type=content_type)
            self.validate_file_content(
                filename=filename,
                content_type=content_type,
                data=file,
            )

            if len(file) > self.settings.max_file_size:
                raise FileSizeExceededError(len(file), self.settings.max_file_size)

            if custom_filename and Path(custom_filename).name != custom_filename:
                raise ValueError("custom_filename must not contain a path")
            safe_filename = custom_filename or self.generate_safe_filename(
                filename,
                filename_prefix,
            )
            file_path = self.get_upload_path(
                upload_kind=normalized_kind,
                group=normalized_group,
                filename=safe_filename,
            )
            relative_path = self.get_relative_path(file_path)
            self.storage.save(file_path, file)

            if content_type is None:
                content_type, _ = mimetypes.guess_type(filename)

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

__all__ = ["FileUploadService", "StagedUpload", "file_upload_service"]
