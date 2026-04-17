"""Configuration for the generic assets feature."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from repom._.discovery import normalize_paths
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


@dataclass
class AssetConfig:
    """Feature settings for fast_domain.assets."""

    enable: bool = field(default=False)
    router_path: str = field(default="fast_domain.assets.api")
    model_location: str = field(default="fast_domain.assets")
    task_packages: str | list[str] | None = field(default="fast_domain.assets.tasks")
    arq_definition_packages: str | list[str] | None = field(
        default="fast_domain.assets.arq.arq_defs"
    )
    purge_retention_days: int = field(default=3)
    verification_stale_after_hours: int = field(default=24 * 30)
    verification_ffprobe_binary: str = field(default="ffprobe")
    youtube_api_key: str | None = field(default=None)
    youtube_metadata_fetcher: Callable[[str], dict[str, Any]] | None = field(default=None, repr=False)
    audio_metadata_verifier: Callable[[Path], dict[str, Any]] | None = field(default=None, repr=False)
    video_metadata_verifier: Callable[[Path], dict[str, Any]] | None = field(default=None, repr=False)
    soft_delete_relation_cleanup: Callable[[AsyncSession, int], Awaitable[None]] | None = field(
        default=None,
        repr=False,
    )
    purge_relation_cleanup: Callable[[Session, int], None] | None = field(default=None, repr=False)

    # Thumbnail download security
    thumbnail_allowed_hosts: list[str] = field(
        default_factory=lambda: ["img.youtube.com", "i.ytimg.com"]
    )
    thumbnail_max_size_bytes: int = field(default=5 * 1024 * 1024)  # 5MB

    # Thumbnail sync timing
    thumbnail_stale_after_hours: int = field(default=24 * 30)  # 30 days

    # Thumbnail upload validation
    thumbnail_allowed_formats: list[str] = field(
        default_factory=lambda: ["JPEG", "PNG", "WEBP"]
    )

    def get_task_packages(self) -> list[str]:
        return normalize_paths(self.task_packages)
