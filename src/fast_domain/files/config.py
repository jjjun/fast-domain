"""Configuration for fast_domain.files."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from fast_domain.files.paths import resolve_within_root


@dataclass
class FileConfig:
    """Feature settings for file uploads and file delivery."""

    upload_path: str | None = field(default=None)
    upload_file_path: str | None = field(default=None)
    upload_asset_path: str | None = field(default=None)
    default_group: str = field(default="general")
    max_file_size: int = field(default=50 * 1024 * 1024)
    # None uses max_file_size plus 1 MiB; zero disables the request-body cap.
    max_request_body_bytes: int | None = field(default=None)
    # Lower caps by content type. Zero disables one; the request-body cap remains.
    max_json_body_bytes: int = field(default=2 * 1024 * 1024)
    max_urlencoded_body_bytes: int = field(default=256 * 1024)
    allowed_extensions: set[str] = field(
        default_factory=lambda: {
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".webp",
            ".avif",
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
            "image/avif",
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

    def get_max_request_body_bytes(self) -> int | None:
        if self.max_request_body_bytes is None:
            return self.max_file_size + 1024 * 1024
        if self.max_request_body_bytes == 0:
            return None
        if self.max_request_body_bytes < 0:
            raise ValueError("max_request_body_bytes must not be negative")
        return self.max_request_body_bytes

    def get_max_json_body_bytes(self) -> int | None:
        if self.max_json_body_bytes == 0:
            return None
        if self.max_json_body_bytes < 0:
            raise ValueError("max_json_body_bytes must not be negative")
        return self.max_json_body_bytes

    def get_max_urlencoded_body_bytes(self) -> int | None:
        if self.max_urlencoded_body_bytes == 0:
            return None
        if self.max_urlencoded_body_bytes < 0:
            raise ValueError("max_urlencoded_body_bytes must not be negative")
        return self.max_urlencoded_body_bytes

    @staticmethod
    def normalize_upload_kind(upload_kind: str) -> str:
        normalized = (upload_kind or "").strip().lower()
        if normalized not in {"file", "asset"}:
            raise ValueError("upload_kind must be either 'file' or 'asset'")
        return normalized

    def normalize_group(self, group: str | None) -> str:
        normalized = self.default_group if group is None else group
        if not normalized:
            raise ValueError("group must not be empty")
        if len(normalized) > 64:
            raise ValueError("group must not exceed 64 characters")
        if re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", normalized) is None:
            raise ValueError(
                "group must contain only letters, digits, underscores, hyphens, and dots"
            )
        reserved_name = normalized.split(".", 1)[0].casefold()
        if reserved_name in {
            "con",
            "prn",
            "aux",
            "nul",
            *(f"com{number}" for number in range(1, 10)),
            *(f"lpt{number}" for number in range(1, 10)),
        }:
            raise ValueError("group must not be a reserved Windows device name")
        return normalized

    def get_upload_dirname(self, upload_kind: str) -> str:
        normalized = self.normalize_upload_kind(upload_kind)
        return "files" if normalized == "file" else "assets"

    def resolve_upload_kind_path(self, data_path: Optional[str], upload_kind: str) -> Optional[str]:
        normalized = self.normalize_upload_kind(upload_kind)

        if normalized == "file" and self.upload_file_path is not None:
            return self.upload_file_path
        if normalized == "asset" and self.upload_asset_path is not None:
            return self.upload_asset_path

        upload_path = self.resolve_upload_path(data_path)
        if upload_path is None:
            return None
        return str(Path(upload_path) / self.get_upload_dirname(normalized))

    def resolve_upload_group_path(
        self,
        data_path: Optional[str],
        *,
        upload_kind: str,
        group: str | None = None,
    ) -> Optional[str]:
        kind_path = self.resolve_upload_kind_path(data_path, upload_kind)
        if kind_path is None:
            return None
        return str(Path(kind_path) / self.normalize_group(group))

    def resolve_storage_path(self, data_path: Optional[str], storage_path: str) -> Path:
        upload_root = self.resolve_upload_path(data_path)
        if upload_root is None:
            raise ValueError("Upload path is not configured")

        root = Path(upload_root).resolve(strict=False)
        path = Path(storage_path)
        candidate = path if path.is_absolute() else root / path
        return resolve_within_root(root, candidate)

    def get_upload_dir(
        self,
        data_path: Optional[str],
        *,
        upload_kind: str,
        group: str | None = None,
    ) -> Path:
        kind_path = self.resolve_upload_kind_path(data_path, upload_kind)
        if kind_path is None:
            raise ValueError("Upload path is not configured")
        normalized_group = self.normalize_group(group)
        upload_root = Path(kind_path).resolve(strict=False)
        upload_dir = (upload_root / normalized_group).resolve(strict=False)
        try:
            upload_dir.relative_to(upload_root)
        except ValueError as exc:
            raise ValueError("upload directory resolves outside upload root") from exc
        return upload_dir

    def build_relative_path(
        self,
        *,
        upload_kind: str,
        group: str | None,
        filename: str,
    ) -> str:
        dirname = self.get_upload_dirname(upload_kind)
        normalized_group = self.normalize_group(group)
        return str(Path(dirname) / normalized_group / filename).replace("\\", "/")


__all__ = ["FileConfig"]
