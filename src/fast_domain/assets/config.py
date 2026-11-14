"""Configuration for the generic assets feature."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from basekit.discovery import normalize_paths

from fast_domain.ytdlp.settings import YtdlpSettings

if TYPE_CHECKING:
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
    failed_retry_after_days: int = field(default=7)
    failed_max_retries: int = field(default=5)
    youtube_api_key: str | None = field(default=None)
    youtube_metadata_fetcher: Callable[[str], dict[str, Any]] | None = field(default=None, repr=False)
    youtube_download_enabled: bool = field(default=False)
    youtube_download_ytdlp_binary: str = field(default="yt-dlp")
    youtube_download_js_runtime: str = field(default="node")
    youtube_download_po_token_provider_enabled: bool = field(default=False)
    youtube_download_po_token_provider_base_url: str = field(
        default="http://127.0.0.1:4416", repr=False
    )
    youtube_download_po_token_provider_version: str = field(default="1.3.2")
    youtube_download_player_client: str | None = field(default=None)
    youtube_download_ffmpeg_binary: str = field(default="ffmpeg")
    youtube_download_ffprobe_binary: str = field(default="ffprobe")
    youtube_download_timeout_seconds: int = field(default=60 * 30)
    youtube_download_max_file_size_bytes: int | None = field(default=4 * 1024**3)
    youtube_download_max_duration_seconds: int | None = field(default=4 * 60 * 60)
    youtube_download_allow_live_streams: bool = field(default=False)
    youtube_download_normal_format: str = field(default="bv*+ba/b")
    youtube_download_audio_format: str = field(default="bestaudio/best")
    youtube_download_video_format: str = field(default="bestvideo/best")
    youtube_download_fallback_format: str | None = field(default=None)
    youtube_download_audio_ext: str = field(default="m4a")
    youtube_download_container: str | None = field(default="mp4")
    authenticated_media_cache_control: str = field(default="private, no-store")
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
    image_max_pixels: int = field(default=50_000_000)

    # Thumbnail sync timing
    thumbnail_stale_after_hours: int = field(default=24 * 30)  # 30 days
    thumbnail_sync_parallelism: int = field(default=1)

    # Thumbnail upload validation
    thumbnail_allowed_formats: list[str] = field(
        default_factory=lambda: ["JPEG", "PNG", "WEBP"]
    )
    image_allowed_extensions: set[str] = field(
        default_factory=lambda: {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif"}
    )
    image_allowed_formats: list[str] = field(
        default_factory=lambda: ["JPEG", "PNG", "GIF", "WEBP", "AVIF"]
    )
    audio_allowed_extensions: set[str] = field(
        default_factory=lambda: {".mp3", ".wav", ".ogg"}
    )

    # Site health check
    site_check_timeout_seconds: int = field(default=10)
    site_check_stale_after_hours: int = field(default=24 * 7)  # 7 days
    site_check_parallelism: int = field(default=1)

    # External URL fetch security
    external_fetch_allow_private_networks: bool = field(default=False)
    external_fetch_allowed_hosts: list[str] | None = field(default=None)
    external_fetch_deadline_seconds: float = field(default=60.0)
    external_fetch_max_redirects: int = field(default=5)
    external_fetch_max_response_bytes: int = field(default=2 * 1024 * 1024)
    external_fetch_proxy_required: bool = field(default=False)

    # Screenshot sync
    screenshot_enabled: bool = field(default=False)
    screenshot_max_size_bytes: int = field(default=10 * 1024 * 1024)  # 10MB
    screenshot_stale_after_hours: int = field(default=24 * 30)  # 30 days
    screenshot_viewport_width: int = field(default=1280)
    screenshot_viewport_height: int = field(default=800)
    screenshot_timeout_seconds: int = field(default=30)
    screenshot_parallelism: int = field(default=1)
    screenshot_java_script_enabled: bool = field(default=False)
    screenshot_blocked_resource_types: list[str] = field(
        default_factory=lambda: ["media", "font"]
    )
    screenshot_allowed_formats: list[str] = field(
        default_factory=lambda: ["PNG", "JPEG"]
    )

    def get_task_packages(self) -> list[str]:
        return normalize_paths(self.task_packages)


def build_ytdlp_settings(assets_config: AssetConfig) -> YtdlpSettings:
    """Map the `youtube_download_*` keys onto the yt-dlp layer's settings."""
    return YtdlpSettings(
        ytdlp_binary=assets_config.youtube_download_ytdlp_binary,
        js_runtime=assets_config.youtube_download_js_runtime,
        po_token_provider_enabled=assets_config.youtube_download_po_token_provider_enabled,
        po_token_provider_base_url=assets_config.youtube_download_po_token_provider_base_url,
        po_token_provider_version=assets_config.youtube_download_po_token_provider_version,
        player_client=assets_config.youtube_download_player_client,
        ffmpeg_binary=assets_config.youtube_download_ffmpeg_binary,
        ffprobe_binary=assets_config.youtube_download_ffprobe_binary,
        timeout_seconds=assets_config.youtube_download_timeout_seconds,
        max_file_size_bytes=assets_config.youtube_download_max_file_size_bytes,
        max_duration_seconds=assets_config.youtube_download_max_duration_seconds,
        allow_live_streams=assets_config.youtube_download_allow_live_streams,
        normal_format=assets_config.youtube_download_normal_format,
        audio_format=assets_config.youtube_download_audio_format,
        video_format=assets_config.youtube_download_video_format,
        fallback_format=assets_config.youtube_download_fallback_format,
        audio_ext=assets_config.youtube_download_audio_ext,
        container=assets_config.youtube_download_container,
    )
