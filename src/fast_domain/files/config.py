"""Configuration for fast_domain.files."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class FileConfig:
    """Feature settings for file uploads and file delivery."""

    upload_path: str | None = field(default=None)
    # Legacy default-group override retained for downstream compatibility.
    # Prefer upload_file_path plus default_group for new configuration.
    upload_general_path: str | None = field(default=None)
    upload_file_path: str | None = field(default=None)
    upload_asset_path: str | None = field(default=None)
    default_group: str = field(default="general")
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

    @staticmethod
    def normalize_upload_kind(upload_kind: str) -> str:
        normalized = (upload_kind or "").strip().lower()
        if normalized not in {"file", "asset"}:
            raise ValueError("upload_kind must be either 'file' or 'asset'")
        return normalized

    def normalize_group(self, group: str | None) -> str:
        normalized = (group or self.default_group).strip().replace("\\", "/").strip("/")
        if not normalized:
            raise ValueError("group must not be empty")
        if "/" in normalized:
            raise ValueError("group must be a single path segment")
        if normalized in {".", ".."}:
            raise ValueError("group must not be '.' or '..'")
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

    def resolve_upload_general_path(self, data_path: Optional[str]) -> Optional[str]:
        """Resolve the legacy default general-file upload path.

        Prefer resolve_upload_group_path(..., upload_kind="file", group=...) in
        new code. This helper remains for downstream compatibility.
        """
        if self.upload_general_path is not None:
            return self.upload_general_path
        return self.resolve_upload_group_path(data_path, upload_kind="file", group=self.default_group)

    def resolve_storage_path(self, data_path: Optional[str], storage_path: str) -> Path:
        upload_root = self.resolve_upload_path(data_path)
        if upload_root is None:
            raise ValueError("Upload path is not configured")

        root = Path(upload_root).resolve(strict=False)
        path = Path(storage_path)
        candidate = path if path.is_absolute() else root / path
        resolved = candidate.resolve(strict=False)

        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError("storage_path resolves outside upload root") from exc

        return resolved

    def get_category_dir(self, *, data_path: Optional[str], category: str) -> Path:
        """Return the file upload directory for a legacy category name."""
        return self.get_upload_dir(data_path, upload_kind="file", group=category)

    def get_upload_dir(
        self,
        data_path: Optional[str],
        *,
        upload_kind: str,
        group: str | None = None,
    ) -> Path:
        group_path = self.resolve_upload_group_path(
            data_path,
            upload_kind=upload_kind,
            group=group,
        )
        if group_path is None:
            raise ValueError("Upload path is not configured")
        return Path(group_path)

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
