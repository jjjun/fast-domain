from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.config import config as fast_domain_config
from fast_domain.invoke.models import TaskLog
from fast_domain.logging import get_logger

logger = get_logger(__name__)

_FS_STATS_CACHE_TTL_SECONDS = 12 * 60 * 60.0
_fs_stats_cache: dict[str, tuple[float, int, int, float]] = {}
_TASK_LOG_COUNT_CACHE_TTL_SECONDS = 12 * 60 * 60.0
_task_log_count_cache: tuple[float, int] | None = None
_RUNTIME_INFO_CACHE_TTL_SECONDS = 60 * 60.0
_runtime_info_cache: dict[tuple[bool, bool], tuple[float, "RuntimeInfo", float]] = {}


@dataclass
class DatabaseInfo:
    backend: str
    target: str
    size_bytes: int | None
    size_text: str
    status: str
    error: str = ""


@dataclass
class RuntimeToolInfo:
    name: str
    configured_binary: str
    resolved_path: str | None
    available: bool
    status: str
    version: str = ""
    error: str = ""


@dataclass
class YoutubeDownloadInfo:
    enabled: bool
    status: str
    tools: list[RuntimeToolInfo] = field(default_factory=list)


@dataclass
class AssetInfo:
    enabled: bool
    upload_root: str
    filesystem_size_bytes: int
    filesystem_size_text: str
    filesystem_file_count: int
    filesystem_cache_refresh_at: str | None = None
    youtube_download: YoutubeDownloadInfo = field(
        default_factory=lambda: YoutubeDownloadInfo(
            enabled=False,
            status="disabled",
        )
    )
    status: str = "ok"
    error: str = ""


@dataclass
class AppInfo:
    root_path: str
    data_path: str
    tasks_enabled: bool
    assets_enabled: bool
    auth_enabled: bool
    arq_enabled: bool
    task_log_count: int | None


@dataclass
class RuntimeInfo:
    response_cache_refresh_at: str | None
    app: AppInfo
    database: DatabaseInfo
    assets: AssetInfo

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _make_runtime_info_cache_key(
    *,
    include_assets_fs: bool,
    include_database_size: bool,
) -> tuple[bool, bool]:
    return include_assets_fs, include_database_size


def _get_cached_runtime_info(
    *,
    include_assets_fs: bool,
    include_database_size: bool,
    now: float | None = None,
) -> RuntimeInfo | None:
    current = time.monotonic() if now is None else now
    cache_key = _make_runtime_info_cache_key(
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
    )
    cached = _runtime_info_cache.get(cache_key)
    if cached is None:
        return None

    cached_at, cached_value, _refresh_at = cached
    if (current - cached_at) >= _RUNTIME_INFO_CACHE_TTL_SECONDS:
        return None

    return cached_value


def _set_cached_runtime_info(
    value: RuntimeInfo,
    *,
    include_assets_fs: bool,
    include_database_size: bool,
    now: float | None = None,
) -> None:
    current = time.monotonic() if now is None else now
    refresh_at = time.time() + _RUNTIME_INFO_CACHE_TTL_SECONDS
    value.response_cache_refresh_at = _format_refresh_at(refresh_at)
    cache_key = _make_runtime_info_cache_key(
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
    )
    _runtime_info_cache[cache_key] = (current, value, refresh_at)


def format_size(size_bytes: int | None) -> str:
    if size_bytes is None:
        return "N/A"

    if size_bytes < 1024:
        return f"{size_bytes} B"

    units = ["KB", "MB", "GB", "TB"]
    size = float(size_bytes)
    for unit in units:
        size /= 1024
        if size < 1024 or unit == units[-1]:
            return f"{size:.2f} {unit}"
    return f"{size_bytes} B"


def _format_refresh_at(refresh_at: float | None) -> str | None:
    if refresh_at is None:
        return None
    return datetime.fromtimestamp(refresh_at, tz=timezone.utc).isoformat()


def _collect_directory_stats(path_str: str) -> tuple[int, int]:
    path = Path(path_str)
    if not path.exists():
        return 0, 0

    total_size = 0
    file_count = 0
    for file_path in path.rglob("*"):
        if not file_path.is_file():
            continue
        file_count += 1
        total_size += file_path.stat().st_size

    return total_size, file_count


def _resolve_sqlite_db_path(db_url: str, root_path: str) -> Path | None:
    if db_url == "sqlite:///:memory:":
        return None

    prefix = "sqlite:///"
    if not db_url.startswith(prefix):
        return None

    raw_path = db_url.replace(prefix, "", 1)
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    return Path(root_path) / candidate


def _collect_database_info_sync() -> DatabaseInfo:
    from sqlalchemy import create_engine
    from repom.config import config as repom_config

    db_url = str(repom_config.db_url)

    if repom_config.db_type == "sqlite":
        db_path = _resolve_sqlite_db_path(db_url, str(repom_config.root_path))
        if db_path is None:
            return DatabaseInfo(
                backend="sqlite",
                target=":memory:",
                size_bytes=None,
                size_text="N/A (in-memory)",
                status="ok",
            )

        exists = db_path.exists()
        size_bytes = db_path.stat().st_size if exists else 0
        return DatabaseInfo(
            backend="sqlite",
            target=str(db_path),
            size_bytes=size_bytes,
            size_text=format_size(size_bytes),
            status="ok" if exists else "unavailable",
            error="" if exists else "SQLite database file not found",
        )

    if repom_config.db_type == "postgres":
        try:
            engine = create_engine(
                repom_config.db_url,
                pool_pre_ping=True,
                connect_args={"connect_timeout": 3},
            )
            try:
                with engine.connect() as conn:
                    size_bytes = int(
                        conn.execute(
                            text("SELECT pg_database_size(current_database())")
                        ).scalar_one()
                    )
            finally:
                engine.dispose()

            target = str(getattr(repom_config, "postgres_db", "") or repom_config.db_name)
            return DatabaseInfo(
                backend="postgres",
                target=target,
                size_bytes=size_bytes,
                size_text=format_size(size_bytes),
                status="ok",
            )
        except Exception as exc:
            target = str(getattr(repom_config, "postgres_db", "") or repom_config.db_name)
            return DatabaseInfo(
                backend="postgres",
                target=target,
                size_bytes=None,
                size_text="N/A",
                status="unavailable",
                error=str(exc),
            )

    return DatabaseInfo(
        backend=str(repom_config.db_type),
        target="",
        size_bytes=None,
        size_text="N/A",
        status="unsupported",
        error=f"Unsupported database backend: {repom_config.db_type}",
    )


async def _collect_database_info_async(
    session: AsyncSession | None,
    *,
    include_database_size: bool = False,
) -> DatabaseInfo:
    from repom.config import config as repom_config

    if repom_config.db_type == "sqlite":
        return _collect_database_info_sync()

    if repom_config.db_type == "postgres":
        target = str(getattr(repom_config, "postgres_db", "") or repom_config.db_name)
        if session is None:
            return DatabaseInfo(
                backend="postgres",
                target=target,
                size_bytes=None,
                size_text="N/A",
                status="unavailable",
                error="Async session is not available",
            )
        if not include_database_size:
            return DatabaseInfo(
                backend="postgres",
                target=target,
                size_bytes=None,
                size_text="N/A (skipped)",
                status="ok",
            )
        try:
            result = await session.execute(
                text("SELECT pg_database_size(current_database())")
            )
            size_bytes = int(result.scalar_one())
            return DatabaseInfo(
                backend="postgres",
                target=target,
                size_bytes=size_bytes,
                size_text=format_size(size_bytes),
                status="ok",
            )
        except Exception as exc:
            return DatabaseInfo(
                backend="postgres",
                target=target,
                size_bytes=None,
                size_text="N/A",
                status="unavailable",
                error=str(exc),
            )

    return DatabaseInfo(
        backend=str(repom_config.db_type),
        target=str(repom_config.db_url),
        size_bytes=None,
        size_text="N/A",
        status="unsupported",
        error=f"Unsupported database backend: {repom_config.db_type}",
    )


def _empty_asset_info(*, enabled: bool, upload_root: str, status: str, error: str = "") -> AssetInfo:
    return AssetInfo(
        enabled=enabled,
        upload_root=upload_root,
        filesystem_size_bytes=0,
        filesystem_size_text=format_size(0),
        filesystem_file_count=0,
        status=status,
        error=error,
    )


def _first_output_line(text: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def _collect_runtime_tool_info(
    *,
    name: str,
    configured_binary: str,
    version_args: list[str] | None = None,
    timeout_seconds: float = 3.0,
) -> RuntimeToolInfo:
    resolved_path = shutil.which(configured_binary)
    if not resolved_path:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=None,
            available=False,
            status="missing",
            error=f"Binary not found: {configured_binary}",
        )

    version_args = version_args or ["--version"]
    try:
        completed = subprocess.run(
            [resolved_path, *version_args],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            error=f"Version check timed out after {timeout_seconds:g}s",
        )
    except OSError as exc:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            error=str(exc),
        )
    except Exception as exc:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            error=str(exc),
        )

    output = _first_output_line(completed.stdout) or _first_output_line(completed.stderr)
    if completed.returncode != 0:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            version=output,
            error=output or f"Version check failed with exit code {completed.returncode}",
        )

    return RuntimeToolInfo(
        name=name,
        configured_binary=configured_binary,
        resolved_path=resolved_path,
        available=True,
        status="ok",
        version=output,
    )


def _collect_youtube_download_info() -> YoutubeDownloadInfo:
    assets_config = fast_domain_config.assets
    enabled = bool(getattr(assets_config, "youtube_download_enabled", False))
    tools = [
        _collect_runtime_tool_info(
            name="yt-dlp",
            configured_binary=getattr(
                assets_config,
                "youtube_download_ytdlp_binary",
                "yt-dlp",
            ),
        ),
        _collect_runtime_tool_info(
            name="ffmpeg",
            configured_binary=getattr(
                assets_config,
                "youtube_download_ffmpeg_binary",
                "ffmpeg",
            ),
            version_args=["-version"],
        ),
        _collect_runtime_tool_info(
            name="ffprobe",
            configured_binary=getattr(
                assets_config,
                "youtube_download_ffprobe_binary",
                "ffprobe",
            ),
            version_args=["-version"],
        ),
    ]

    if not enabled:
        status = "disabled"
    elif all(tool.available for tool in tools):
        status = "ok"
    else:
        status = "unavailable"

    return YoutubeDownloadInfo(
        enabled=enabled,
        status=status,
        tools=tools,
    )


def _get_cached_task_log_count(now: float | None = None) -> int | None:
    global _task_log_count_cache

    if _task_log_count_cache is None:
        return None

    current = time.monotonic() if now is None else now
    cached_at, cached_value = _task_log_count_cache
    if (current - cached_at) >= _TASK_LOG_COUNT_CACHE_TTL_SECONDS:
        return None

    return cached_value


def _set_cached_task_log_count(value: int, now: float | None = None) -> None:
    global _task_log_count_cache
    current = time.monotonic() if now is None else now
    _task_log_count_cache = (current, value)


async def _collect_task_log_count_async(session: AsyncSession | None) -> int | None:
    cached_value = _get_cached_task_log_count()
    if cached_value is not None:
        return cached_value

    if session is None:
        return None

    try:
        result = await session.execute(select(func.count()).select_from(TaskLog))
        count = int(result.scalar_one())
    except Exception as exc:
        logger.warning("Failed to collect task log count: %s", exc)
        return None

    _set_cached_task_log_count(count)
    return count


def _collect_task_log_count_sync() -> int | None:
    from repom.database import get_reusable_sync_transaction

    cached_value = _get_cached_task_log_count()
    if cached_value is not None:
        return cached_value

    try:
        with get_reusable_sync_transaction() as session:
            count = int(session.query(TaskLog).count())
    except Exception as exc:
        logger.warning("Failed to collect task log count: %s", exc)
        return None

    _set_cached_task_log_count(count)
    return count


async def _collect_directory_stats_async(
    path_str: str,
    *,
    include_assets_fs: bool,
) -> tuple[int, int, float | None, float]:
    phase_start = time.perf_counter()
    if not include_assets_fs:
        return 0, 0, None, (time.perf_counter() - phase_start) * 1000

    now = time.monotonic()
    cached = _fs_stats_cache.get(path_str)
    if cached and (now - cached[0]) < _FS_STATS_CACHE_TTL_SECONDS:
        return cached[1], cached[2], cached[3], (time.perf_counter() - phase_start) * 1000

    total_size, file_count = await asyncio.to_thread(_collect_directory_stats, path_str)
    refresh_at = time.time() + _FS_STATS_CACHE_TTL_SECONDS
    _fs_stats_cache[path_str] = (now, total_size, file_count, refresh_at)
    return total_size, file_count, refresh_at, (time.perf_counter() - phase_start) * 1000


async def _collect_asset_info_with_phase_async(
    session: AsyncSession | None,
    *,
    include_assets_fs: bool,
) -> tuple[AssetInfo, float, float]:
    upload_root = fast_domain_config.files.resolve_upload_kind_path(
        fast_domain_config.data_path,
        "asset",
    ) or ""

    filesystem_size, file_count, filesystem_refresh_at, filesystem_elapsed_ms = await _collect_directory_stats_async(
        upload_root,
        include_assets_fs=include_assets_fs,
    )

    assets_start = time.perf_counter()
    _ = session

    if not fast_domain_config.assets.enable:
        asset_info = _empty_asset_info(
            enabled=False,
            upload_root=upload_root,
            status="disabled",
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        asset_info.filesystem_cache_refresh_at = _format_refresh_at(filesystem_refresh_at)
        asset_info.youtube_download = _collect_youtube_download_info()
        return asset_info, filesystem_elapsed_ms, (time.perf_counter() - assets_start) * 1000

    asset_info = AssetInfo(
        enabled=True,
        upload_root=upload_root,
        filesystem_size_bytes=filesystem_size,
        filesystem_size_text=format_size(filesystem_size),
        filesystem_file_count=file_count,
        filesystem_cache_refresh_at=_format_refresh_at(filesystem_refresh_at),
        youtube_download=_collect_youtube_download_info(),
        status="ok",
    )
    return asset_info, filesystem_elapsed_ms, (time.perf_counter() - assets_start) * 1000


async def collect_runtime_info(
    session: AsyncSession | None = None,
    *,
    include_assets_fs: bool = True,
    include_database_size: bool = False,
) -> RuntimeInfo:
    cached_runtime_info = _get_cached_runtime_info(
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
    )
    if cached_runtime_info is not None:
        logger.info(
            "endpoint=/info phase=response_cache status=hit include_assets_fs=%s include_database_size=%s",
            include_assets_fs,
            include_database_size,
        )
        return cached_runtime_info

    logger.info(
        "endpoint=/info phase=response_cache status=miss include_assets_fs=%s include_database_size=%s",
        include_assets_fs,
        include_database_size,
    )
    total_start = time.perf_counter()
    task_log_count_start = time.perf_counter()
    task_log_count = await _collect_task_log_count_async(session)
    task_log_count_elapsed_ms = (time.perf_counter() - task_log_count_start) * 1000

    app_info = AppInfo(
        root_path=str(fast_domain_config.root_path),
        data_path=str(fast_domain_config.data_path),
        tasks_enabled=bool(fast_domain_config.tasks.enable),
        assets_enabled=bool(fast_domain_config.assets.enable),
        auth_enabled=bool(fast_domain_config.auth.enable),
        arq_enabled=bool(fast_domain_config.arq.enable),
        task_log_count=task_log_count,
    )

    database_start = time.perf_counter()
    database_info = await _collect_database_info_async(
        session,
        include_database_size=include_database_size,
    )
    database_elapsed_ms = (time.perf_counter() - database_start) * 1000

    asset_info, assets_filesystem_elapsed_ms, assets_elapsed_ms = await _collect_asset_info_with_phase_async(
        session,
        include_assets_fs=include_assets_fs,
    )

    total_elapsed_ms = (time.perf_counter() - total_start) * 1000
    logger.info("endpoint=/info phase=task_log_count elapsed_ms=%.2f", task_log_count_elapsed_ms)
    logger.info("endpoint=/info phase=database elapsed_ms=%.2f", database_elapsed_ms)
    logger.info(
        "endpoint=/info phase=assets_filesystem elapsed_ms=%.2f",
        assets_filesystem_elapsed_ms,
    )
    logger.info("endpoint=/info phase=assets elapsed_ms=%.2f", assets_elapsed_ms)
    logger.info("endpoint=/info phase=total elapsed_ms=%.2f", total_elapsed_ms)

    runtime_info = RuntimeInfo(
        response_cache_refresh_at=None,
        app=app_info,
        database=database_info,
        assets=asset_info,
    )
    _set_cached_runtime_info(
        runtime_info,
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
    )
    return runtime_info


def collect_runtime_info_sync() -> RuntimeInfo:
    app_info = AppInfo(
        root_path=str(fast_domain_config.root_path),
        data_path=str(fast_domain_config.data_path),
        tasks_enabled=bool(fast_domain_config.tasks.enable),
        assets_enabled=bool(fast_domain_config.assets.enable),
        auth_enabled=bool(fast_domain_config.auth.enable),
        arq_enabled=bool(fast_domain_config.arq.enable),
        task_log_count=_collect_task_log_count_sync(),
    )
    database_info = _collect_database_info_sync()
    asset_info = _empty_asset_info(
        enabled=bool(fast_domain_config.assets.enable),
        upload_root=fast_domain_config.files.resolve_upload_kind_path(
            fast_domain_config.data_path,
            "asset",
        ) or "",
        status="disabled" if not fast_domain_config.assets.enable else "ok",
        error="",
    )
    filesystem_size, file_count = _collect_directory_stats(asset_info.upload_root)
    asset_info.filesystem_size_bytes = filesystem_size
    asset_info.filesystem_size_text = format_size(filesystem_size)
    asset_info.filesystem_file_count = file_count
    asset_info.youtube_download = _collect_youtube_download_info()

    return RuntimeInfo(
        response_cache_refresh_at=None,
        app=app_info,
        database=database_info,
        assets=asset_info,
    )
