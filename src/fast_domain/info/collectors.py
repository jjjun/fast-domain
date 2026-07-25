from __future__ import annotations

import asyncio
import time
from pathlib import Path

from basekit.logging import get_logger
from repom.diagnostics.database_info import (
    DatabaseInfo,
    collect_database_info_async,
    collect_database_info_sync,
    format_size,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.config import config as fast_domain_config
from fast_domain.info import cache
from fast_domain.info.models import AssetInfo
from fast_domain.info.runtime_tools import (
    collect_youtube_download_info,
    collect_youtube_download_info_async,
)
from fast_domain.invoke.models import TaskLog

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=fast_domain_config.log_file_path,
    sqlalchemy_echo=getattr(fast_domain_config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(fast_domain_config, "sqlalchemy_echo_level", "INFO"),
)


def _collect_directory_stats(path_str: str) -> tuple[int, int]:
    path = Path(path_str)
    if not path.exists():
        return 0, 0
    total_size = file_count = 0
    for file_path in path.rglob("*"):
        if file_path.is_file():
            file_count += 1
            total_size += file_path.stat().st_size
    return total_size, file_count


def _collect_database_info_sync() -> DatabaseInfo:
    return collect_database_info_sync()


async def _collect_database_info_async(
    session: AsyncSession | None, *, include_database_size: bool = False
) -> DatabaseInfo:
    return await collect_database_info_async(
        session, include_database_size=include_database_size
    )


def _empty_asset_info(
    *, enabled: bool, upload_root: str, status: str, error: str = ""
) -> AssetInfo:
    return AssetInfo(
        enabled, upload_root, 0, format_size(0), 0, status=status, error=error
    )


def _get_cached_task_log_count(now: float | None = None) -> int | None:
    if cache.task_log_count_cache is None:
        return None
    current = time.monotonic() if now is None else now
    cached_at, value = cache.task_log_count_cache
    return (
        value if current - cached_at < cache.TASK_LOG_COUNT_CACHE_TTL_SECONDS else None
    )


def _set_cached_task_log_count(value: int, now: float | None = None) -> None:
    cache.task_log_count_cache = (time.monotonic() if now is None else now, value)


async def _collect_task_log_count_async(session: AsyncSession | None) -> int | None:
    if (cached := _get_cached_task_log_count()) is not None:
        return cached
    if session is None:
        return None
    try:
        count = int(
            (
                await session.execute(select(func.count()).select_from(TaskLog))
            ).scalar_one()
        )
    except Exception as exc:
        logger.warning("Failed to collect task log count: %s", exc)
        return None
    _set_cached_task_log_count(count)
    return count


def _collect_task_log_count_sync() -> int | None:
    from repom.database import get_reusable_sync_transaction

    if (cached := _get_cached_task_log_count()) is not None:
        return cached
    try:
        with get_reusable_sync_transaction() as session:
            count = int(session.query(TaskLog).count())
    except Exception as exc:
        logger.warning("Failed to collect task log count: %s", exc)
        return None
    _set_cached_task_log_count(count)
    return count


async def _collect_directory_stats_async(
    path_str: str, *, include_assets_fs: bool
) -> tuple[int, int, float | None, float]:
    phase_start = time.perf_counter()
    if not include_assets_fs:
        return 0, 0, None, (time.perf_counter() - phase_start) * 1000
    now = time.monotonic()
    cached = cache.fs_stats_cache.get(path_str)
    if cached and now - cached[0] < cache.FS_STATS_CACHE_TTL_SECONDS:
        return (
            cached[1],
            cached[2],
            cached[3],
            (time.perf_counter() - phase_start) * 1000,
        )
    total_size, file_count = await asyncio.to_thread(_collect_directory_stats, path_str)
    refresh_at = time.time() + cache.FS_STATS_CACHE_TTL_SECONDS
    cache.fs_stats_cache[path_str] = (now, total_size, file_count, refresh_at)
    return (
        total_size,
        file_count,
        refresh_at,
        (time.perf_counter() - phase_start) * 1000,
    )


async def _collect_asset_info_with_phase_async(
    session: AsyncSession | None, *, include_assets_fs: bool
) -> tuple[AssetInfo, float, float]:
    upload_root = (
        fast_domain_config.files.resolve_upload_kind_path(
            fast_domain_config.data_path, "asset"
        )
        or ""
    )
    size, count, refresh_at, filesystem_elapsed = await _collect_directory_stats_async(
        upload_root, include_assets_fs=include_assets_fs
    )
    assets_start = time.perf_counter()
    info = _empty_asset_info(
        enabled=bool(fast_domain_config.assets.enable),
        upload_root=upload_root,
        status="ok" if fast_domain_config.assets.enable else "disabled",
    )
    (
        info.filesystem_size_bytes,
        info.filesystem_size_text,
        info.filesystem_file_count,
    ) = size, format_size(size), count
    info.filesystem_cache_refresh_at = cache.format_refresh_at(refresh_at)
    info.youtube_download = await collect_youtube_download_info_async()
    return info, filesystem_elapsed, (time.perf_counter() - assets_start) * 1000


def collect_asset_info_sync() -> AssetInfo:
    upload_root = (
        fast_domain_config.files.resolve_upload_kind_path(
            fast_domain_config.data_path, "asset"
        )
        or ""
    )
    info = _empty_asset_info(
        enabled=bool(fast_domain_config.assets.enable),
        upload_root=upload_root,
        status="ok" if fast_domain_config.assets.enable else "disabled",
    )
    size, count = _collect_directory_stats(upload_root)
    (
        info.filesystem_size_bytes,
        info.filesystem_size_text,
        info.filesystem_file_count,
    ) = size, format_size(size), count
    info.youtube_download = collect_youtube_download_info()
    return info
