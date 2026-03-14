"""Configuration for fast_domain.files."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class FileConfig:
    """Feature settings for file uploads and file delivery."""

    upload_path: str | None = field(default=None)
    upload_general_path: str | None = field(default=None)
    max_file_size: int = field(default=50 * 1024 * 1024)
    max_files_per_upload: int = field(default=10)
    allowed_extensions: set[str] = field(
        default_factory=lambda: {
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".webp",
            ".mp4",
            ".webm",
            ".mov",
            ".avi",
            ".mp3",
            ".wav",
            ".ogg",
            ".pdf",
            ".txt",
            ".md",
        }
    )
    allowed_mime_types: set[str] = field(
        default_factory=lambda: {
            "image/jpeg",
            "image/png",
            "image/gif",
            "image/webp",
            "video/mp4",
            "video/webm",
            "video/quicktime",
            "video/x-msvideo",
            "audio/mpeg",
            "audio/wav",
            "audio/ogg",
            "application/pdf",
            "text/plain",
            "text/markdown",
        }
    )

    def resolve_upload_path(self, data_path: Optional[str]) -> Optional[str]:
        if self.upload_path is not None:
            return self.upload_path
        if data_path is None:
            return None
        return str(Path(data_path) / "uploads")

    def resolve_upload_general_path(self, data_path: Optional[str]) -> Optional[str]:
        if self.upload_general_path is not None:
            return self.upload_general_path
        upload_path = self.resolve_upload_path(data_path)
        if upload_path is None:
            return None
        return str(Path(upload_path) / "general")

    def get_category_dir(self, *, data_path: Optional[str], category: str) -> Path:
        del category
        general_path = self.resolve_upload_general_path(data_path)
        if general_path is None:
            raise ValueError("Upload general path is not configured")
        return Path(general_path)


__all__ = ["FileConfig"]
