from __future__ import annotations

import asyncio
import shutil  # noqa: F401
import subprocess  # noqa: F401
import sys  # noqa: F401
import time

import psutil  # noqa: F401
from basekit.logging import get_logger
from repom.diagnostics.database_info import DatabaseInfo
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.config import config as fast_domain_config
from fast_domain.info import cache
from fast_domain.info.collectors import (
    _collect_asset_info_with_phase_async,
    _collect_database_info_async,
    _collect_database_info_sync,
    _collect_directory_stats,
    _collect_directory_stats_async,
    _collect_task_log_count_async,
    _collect_task_log_count_sync,
    collect_asset_info_sync,
)
from fast_domain.info.file_descriptors import collect_file_descriptor_info
from fast_domain.info.models import (
    AppInfo,
    AssetInfo,
    FileDescriptorInfo,
    RuntimeInfo,
    RuntimeToolInfo,
    YoutubeDownloadInfo,
)
from fast_domain.info.runtime_tools import (
    FFMPEG_MINIMUM_VERSION,
    YT_DLP_STALE_VERSION_DAYS,
    _collect_runtime_tool_info,
    _normalized_version_text,
    _version_from_output,
    collect_verification_ffprobe_info,
    collect_youtube_download_info,
)

__all__ = [
    "AppInfo",
    "AssetInfo",
    "DatabaseInfo",
    "FFMPEG_MINIMUM_VERSION",
    "FileDescriptorInfo",
    "RuntimeInfo",
    "RuntimeToolInfo",
    "YT_DLP_STALE_VERSION_DAYS",
    "YoutubeDownloadInfo",
    "_collect_database_info_async",
    "_collect_database_info_sync",
    "_collect_directory_stats",
    "_collect_directory_stats_async",
    "_collect_runtime_tool_info",
    "_collect_task_log_count_async",
    "_collect_task_log_count_sync",
    "_collect_asset_info_with_phase_async",
    "_normalized_version_text",
    "_version_from_output",
    "collect_file_descriptor_info",
    "collect_runtime_info",
    "collect_runtime_info_sync",
    "collect_verification_ffprobe_info",
    "collect_youtube_download_info",
]

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=fast_domain_config.log_file_path,
    sqlalchemy_echo=getattr(fast_domain_config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(fast_domain_config, "sqlalchemy_echo_level", "INFO"),
)

# Compatibility exports for callers that previously imported these service helpers.
_FS_STATS_CACHE_TTL_SECONDS = cache.FS_STATS_CACHE_TTL_SECONDS
_TASK_LOG_COUNT_CACHE_TTL_SECONDS = cache.TASK_LOG_COUNT_CACHE_TTL_SECONDS
_RUNTIME_INFO_CACHE_TTL_SECONDS = cache.RUNTIME_INFO_CACHE_TTL_SECONDS


def _make_runtime_info_cache_key(
    *, include_assets_fs: bool, include_database_size: bool
) -> tuple[bool, bool]:
    return cache.make_runtime_info_cache_key(
        include_assets_fs=include_assets_fs, include_database_size=include_database_size
    )


def _get_cached_runtime_info(
    *, include_assets_fs: bool, include_database_size: bool, now: float | None = None
) -> RuntimeInfo | None:
    return cache.get_cached_runtime_info(
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
        now=now,
    )


def _set_cached_runtime_info(
    value: RuntimeInfo,
    *,
    include_assets_fs: bool,
    include_database_size: bool,
    now: float | None = None,
) -> None:
    cache.set_cached_runtime_info(
        value,
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
        now=now,
    )


def _app_info(task_log_count: int | None) -> AppInfo:
    return AppInfo(
        root_path=str(fast_domain_config.root_path),
        data_path=str(fast_domain_config.data_path),
        tasks_enabled=bool(fast_domain_config.tasks.enable),
        assets_enabled=bool(fast_domain_config.assets.enable),
        auth_enabled=bool(fast_domain_config.auth.enable),
        arq_enabled=bool(fast_domain_config.arq.enable),
        task_log_count=task_log_count,
    )


async def _refresh_runtime_info(
    session: AsyncSession | None,
    *,
    include_assets_fs: bool,
    include_database_size: bool,
) -> RuntimeInfo:
    total_start = time.perf_counter()
    task_log_count = (
        await _collect_task_log_count_async(session)
        if fast_domain_config.tasks.enable
        else None
    )
    database_info, asset_result = await asyncio.gather(
        _collect_database_info_async(
            session, include_database_size=include_database_size
        ),
        _collect_asset_info_with_phase_async(
            session, include_assets_fs=include_assets_fs
        ),
    )
    asset_info, filesystem_elapsed_ms, assets_elapsed_ms = asset_result
    logger.info(
        "endpoint=/info phase=assets_filesystem elapsed_ms=%.2f", filesystem_elapsed_ms
    )
    logger.info("endpoint=/info phase=assets elapsed_ms=%.2f", assets_elapsed_ms)
    logger.info(
        "endpoint=/info phase=total elapsed_ms=%.2f",
        (time.perf_counter() - total_start) * 1000,
    )
    return RuntimeInfo(None, _app_info(task_log_count), database_info, asset_info)


async def collect_runtime_info(
    session: AsyncSession | None = None,
    *,
    include_assets_fs: bool = True,
    include_database_size: bool = False,
) -> RuntimeInfo:
    cached = _get_cached_runtime_info(
        include_assets_fs=include_assets_fs, include_database_size=include_database_size
    )
    if cached is not None:
        logger.info(
            "endpoint=/info phase=response_cache status=hit include_assets_fs=%s include_database_size=%s",
            include_assets_fs,
            include_database_size,
        )
        return cached
    key = _make_runtime_info_cache_key(
        include_assets_fs=include_assets_fs, include_database_size=include_database_size
    )
    refresh = cache.runtime_info_refreshes.get(key)
    if refresh is None:
        refresh = asyncio.create_task(
            _refresh_runtime_info(
                session,
                include_assets_fs=include_assets_fs,
                include_database_size=include_database_size,
            )
        )
        cache.runtime_info_refreshes[key] = refresh
    try:
        runtime_info = await refresh
    finally:
        if cache.runtime_info_refreshes.get(key) is refresh and refresh.done():
            cache.runtime_info_refreshes.pop(key, None)
    cached = _get_cached_runtime_info(
        include_assets_fs=include_assets_fs, include_database_size=include_database_size
    )
    if cached is not None:
        return cached
    _set_cached_runtime_info(
        runtime_info,
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
    )
    return runtime_info


def collect_runtime_info_sync() -> RuntimeInfo:
    task_log_count = (
        _collect_task_log_count_sync() if fast_domain_config.tasks.enable else None
    )
    return RuntimeInfo(
        None,
        _app_info(task_log_count),
        _collect_database_info_sync(),
        collect_asset_info_sync(),
    )
