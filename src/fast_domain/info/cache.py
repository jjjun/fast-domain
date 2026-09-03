from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from fast_domain.info.models import RuntimeInfo, RuntimeToolInfo, YoutubeDownloadInfo

FS_STATS_CACHE_TTL_SECONDS = 12 * 60 * 60.0
TASK_LOG_COUNT_CACHE_TTL_SECONDS = 12 * 60 * 60.0
RUNTIME_INFO_CACHE_TTL_SECONDS = 60 * 60.0
YOUTUBE_DOWNLOAD_INFO_CACHE_TTL_SECONDS = 5 * 60.0
PO_TOKEN_PROVIDER_INFO_CACHE_TTL_SECONDS = 5 * 60.0

fs_stats_cache: dict[str, tuple[float, int, int, float]] = {}
task_log_count_cache: tuple[float, int] | None = None
runtime_info_cache: dict[tuple[bool, bool], tuple[float, RuntimeInfo, float]] = {}
runtime_info_refreshes: dict[tuple[bool, bool], asyncio.Task[RuntimeInfo]] = {}
youtube_download_info_cache: tuple[float, YoutubeDownloadInfo] | None = None
po_token_provider_info_cache: tuple[float, list[RuntimeToolInfo]] | None = None


def reset_info_caches() -> None:
    global task_log_count_cache, youtube_download_info_cache, po_token_provider_info_cache

    fs_stats_cache.clear()
    task_log_count_cache = None
    runtime_info_cache.clear()
    runtime_info_refreshes.clear()
    youtube_download_info_cache = None
    po_token_provider_info_cache = None


def make_runtime_info_cache_key(
    *, include_assets_fs: bool, include_database_size: bool
) -> tuple[bool, bool]:
    return include_assets_fs, include_database_size


def format_refresh_at(refresh_at: float | None) -> str | None:
    if refresh_at is None:
        return None
    return datetime.fromtimestamp(refresh_at, tz=timezone.utc).isoformat()


def get_cached_youtube_download_info(
    now: float | None = None,
) -> YoutubeDownloadInfo | None:
    if youtube_download_info_cache is None:
        return None
    current = time.monotonic() if now is None else now
    cached_at, value = youtube_download_info_cache
    if current - cached_at >= YOUTUBE_DOWNLOAD_INFO_CACHE_TTL_SECONDS:
        return None
    return value


def set_cached_youtube_download_info(
    value: YoutubeDownloadInfo, now: float | None = None
) -> None:
    global youtube_download_info_cache
    youtube_download_info_cache = (time.monotonic() if now is None else now, value)


def get_cached_po_token_provider_info(
    now: float | None = None,
) -> list[RuntimeToolInfo] | None:
    if po_token_provider_info_cache is None:
        return None
    current = time.monotonic() if now is None else now
    cached_at, value = po_token_provider_info_cache
    if current - cached_at >= PO_TOKEN_PROVIDER_INFO_CACHE_TTL_SECONDS:
        return None
    return value


def set_cached_po_token_provider_info(
    value: list[RuntimeToolInfo], now: float | None = None
) -> None:
    global po_token_provider_info_cache
    po_token_provider_info_cache = (time.monotonic() if now is None else now, value)


def get_cached_runtime_info(
    *, include_assets_fs: bool, include_database_size: bool, now: float | None = None
) -> RuntimeInfo | None:
    current = time.monotonic() if now is None else now
    cached = runtime_info_cache.get(
        make_runtime_info_cache_key(
            include_assets_fs=include_assets_fs,
            include_database_size=include_database_size,
        )
    )
    if cached is None or (current - cached[0]) >= RUNTIME_INFO_CACHE_TTL_SECONDS:
        return None
    return cached[1]


def set_cached_runtime_info(
    value: RuntimeInfo,
    *,
    include_assets_fs: bool,
    include_database_size: bool,
    now: float | None = None,
) -> None:
    current = time.monotonic() if now is None else now
    refresh_at = time.time() + RUNTIME_INFO_CACHE_TTL_SECONDS
    value.response_cache_refresh_at = format_refresh_at(refresh_at)
    runtime_info_cache[
        make_runtime_info_cache_key(
            include_assets_fs=include_assets_fs,
            include_database_size=include_database_size,
        )
    ] = (current, value, refresh_at)
