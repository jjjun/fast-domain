from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from fast_domain.info.models import RuntimeInfo

FS_STATS_CACHE_TTL_SECONDS = 12 * 60 * 60.0
TASK_LOG_COUNT_CACHE_TTL_SECONDS = 12 * 60 * 60.0
RUNTIME_INFO_CACHE_TTL_SECONDS = 60 * 60.0

fs_stats_cache: dict[str, tuple[float, int, int, float]] = {}
task_log_count_cache: tuple[float, int] | None = None
runtime_info_cache: dict[tuple[bool, bool], tuple[float, RuntimeInfo, float]] = {}
runtime_info_refreshes: dict[tuple[bool, bool], asyncio.Task[RuntimeInfo]] = {}


def reset_info_caches() -> None:
    global task_log_count_cache

    fs_stats_cache.clear()
    task_log_count_cache = None
    runtime_info_cache.clear()
    runtime_info_refreshes.clear()


def make_runtime_info_cache_key(
    *, include_assets_fs: bool, include_database_size: bool
) -> tuple[bool, bool]:
    return include_assets_fs, include_database_size


def format_refresh_at(refresh_at: float | None) -> str | None:
    if refresh_at is None:
        return None
    return datetime.fromtimestamp(refresh_at, tz=timezone.utc).isoformat()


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
