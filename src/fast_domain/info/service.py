from __future__ import annotations

import asyncio
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import psutil
from basekit.logging import get_logger
from repom.diagnostics.database_info import (
    DatabaseInfo,
    format_size,
)
from repom.diagnostics.database_info import (
    collect_database_info_async as collect_repom_database_info_async,
)
from repom.diagnostics.database_info import (
    collect_database_info_sync as collect_repom_database_info_sync,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.config import config as fast_domain_config
from fast_domain.invoke.models import TaskLog

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=fast_domain_config.log_file_path,
    sqlalchemy_echo=getattr(fast_domain_config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(fast_domain_config, "sqlalchemy_echo_level", "INFO"),
)

_FS_STATS_CACHE_TTL_SECONDS = 12 * 60 * 60.0
_fs_stats_cache: dict[str, tuple[float, int, int, float]] = {}
_TASK_LOG_COUNT_CACHE_TTL_SECONDS = 12 * 60 * 60.0
_task_log_count_cache: tuple[float, int] | None = None
_RUNTIME_INFO_CACHE_TTL_SECONDS = 60 * 60.0
_runtime_info_cache: dict[tuple[bool, bool], tuple[float, "RuntimeInfo", float]] = {}
YT_DLP_STALE_VERSION_DAYS = 90
FFMPEG_MINIMUM_VERSION: tuple[int, ...] | None = (6, 1, 1)


@dataclass
class RuntimeToolInfo:
    name: str
    configured_binary: str
    resolved_path: str | None
    available: bool
    status: str
    in_project_env: bool = False
    version: str = ""
    normalized_version: str | None = None
    version_age_days: int | None = None
    minimum_version: str | None = None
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


@dataclass
class FileDescriptorInfo:
    pid: int
    open_fd_count: int | None
    open_handle_count: int | None
    fd_limit_soft: int | None
    fd_limit_hard: int | None
    fd_usage_ratio: float | None
    connection_count: int
    connections_by_status: dict[str, int]
    connections_by_protocol: dict[str, int]
    connections_by_local_port: dict[str, int]
    status: str
    error: str = ""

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


def _collect_database_info_sync() -> DatabaseInfo:
    return collect_repom_database_info_sync()


async def _collect_database_info_async(
    session: AsyncSession | None,
    *,
    include_database_size: bool = False,
) -> DatabaseInfo:
    return await collect_repom_database_info_async(
        session,
        include_database_size=include_database_size,
    )


def _empty_asset_info(
    *, enabled: bool, upload_root: str, status: str, error: str = ""
) -> AssetInfo:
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


def _is_in_project_env(resolved_path: str) -> bool:
    if sys.prefix == sys.base_prefix:
        return False

    try:
        Path(resolved_path).resolve().relative_to(Path(sys.prefix).resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def _yt_dlp_version_age_days(version: str, *, today: date | None = None) -> int | None:
    try:
        version_date = datetime.strptime(version, "%Y.%m.%d").date()
    except ValueError:
        return None
    return ((today or date.today()) - version_date).days


def _version_match_from_output(output: str, *, name: str) -> re.Match[str] | None:
    if name == "yt-dlp":
        match = re.fullmatch(r"(\d+(?:\.\d+)+)", output)
        if match is not None:
            return match

    return re.search(
        rf"\b{re.escape(name)}\s+version\s+(?:n)?(\d+(?:\.\d+)+)",
        output,
        re.IGNORECASE,
    )


def _version_from_output(output: str, *, name: str) -> tuple[int, ...] | None:
    match = _version_match_from_output(output, name=name)
    if match is None:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _normalized_version_text(output: str, *, name: str) -> str | None:
    match = _version_match_from_output(output, name=name)
    if match is None:
        return None
    return match.group(1)


def _version_is_at_least(version: tuple[int, ...], minimum: tuple[int, ...]) -> bool:
    length = max(len(version), len(minimum))
    return version + (0,) * (length - len(version)) >= minimum + (0,) * (
        length - len(minimum)
    )


def _collect_runtime_tool_info(
    *,
    name: str,
    configured_binary: str,
    version_args: list[str] | None = None,
    minimum_version: tuple[int, ...] | None = None,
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

    in_project_env = _is_in_project_env(resolved_path)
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
            in_project_env=in_project_env,
            error=f"Version check timed out after {timeout_seconds:g}s",
        )
    except OSError as exc:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            in_project_env=in_project_env,
            error=str(exc),
        )
    except Exception as exc:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            in_project_env=in_project_env,
            error=str(exc),
        )

    output = _first_output_line(completed.stdout) or _first_output_line(
        completed.stderr
    )
    detected_version = _version_from_output(output, name=name)
    normalized_version = _normalized_version_text(output, name=name)
    if completed.returncode != 0:
        return RuntimeToolInfo(
            name=name,
            configured_binary=configured_binary,
            resolved_path=resolved_path,
            available=False,
            status="unavailable",
            in_project_env=in_project_env,
            version=output,
            normalized_version=normalized_version,
            version_age_days=(
                _yt_dlp_version_age_days(output) if name == "yt-dlp" else None
            ),
            error=output
            or f"Version check failed with exit code {completed.returncode}",
        )

    if minimum_version is not None:
        minimum_version_text = ".".join(map(str, minimum_version))
        if detected_version is None:
            return RuntimeToolInfo(
                name=name,
                configured_binary=configured_binary,
                resolved_path=resolved_path,
                available=True,
                status="unknown_version",
                in_project_env=in_project_env,
                version=output,
                normalized_version=normalized_version,
                minimum_version=minimum_version_text,
                error=(
                    "Could not determine version from output; cannot verify the "
                    f"supported minimum {minimum_version_text}"
                ),
            )
        if not _version_is_at_least(detected_version, minimum_version):
            return RuntimeToolInfo(
                name=name,
                configured_binary=configured_binary,
                resolved_path=resolved_path,
                available=True,
                status="below_minimum_version",
                in_project_env=in_project_env,
                version=output,
                normalized_version=normalized_version,
                minimum_version=minimum_version_text,
                error=(
                    f"Version {output or 'unknown'} is below the supported minimum "
                    f"{minimum_version_text}"
                ),
            )

    return RuntimeToolInfo(
        name=name,
        configured_binary=configured_binary,
        resolved_path=resolved_path,
        available=True,
        status="ok",
        in_project_env=in_project_env,
        version=output,
        normalized_version=normalized_version,
        version_age_days=(
            _yt_dlp_version_age_days(output) if name == "yt-dlp" else None
        ),
        minimum_version=(
            ".".join(map(str, minimum_version)) if minimum_version is not None else None
        ),
    )


def _process_open_fd_count(process: psutil.Process) -> int | None:
    if hasattr(process, "num_fds"):
        return int(process.num_fds())
    return None


def _process_open_handle_count(process: psutil.Process) -> int | None:
    if hasattr(process, "num_handles"):
        return int(process.num_handles())
    return None


def _process_fd_limits(process: psutil.Process) -> tuple[int | None, int | None]:
    if not hasattr(process, "rlimit") or not hasattr(psutil, "RLIMIT_NOFILE"):
        return None, None

    soft, hard = process.rlimit(psutil.RLIMIT_NOFILE)
    return int(soft), int(hard)


def _connection_protocol(conn: Any) -> str:
    if conn.family == socket.AF_INET:
        family = "tcp4" if conn.type == socket.SOCK_STREAM else "udp4"
    elif conn.family == socket.AF_INET6:
        family = "tcp6" if conn.type == socket.SOCK_STREAM else "udp6"
    else:
        family = str(conn.family)

    if conn.type == socket.SOCK_STREAM:
        return family
    if conn.type == socket.SOCK_DGRAM:
        return family
    return f"{family}/{conn.type}"


def _connection_local_port(conn: Any) -> str | None:
    laddr = getattr(conn, "laddr", None)
    if not laddr:
        return None

    if isinstance(laddr, tuple) and len(laddr) >= 2:
        return str(laddr[1])

    port = getattr(laddr, "port", None)
    if port is not None:
        return str(port)
    return None


def _increment(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


def collect_file_descriptor_info() -> FileDescriptorInfo:
    process = psutil.Process()
    open_fd_count: int | None = None
    open_handle_count: int | None = None
    fd_limit_soft: int | None = None
    fd_limit_hard: int | None = None
    errors: list[str] = []

    try:
        open_fd_count = _process_open_fd_count(process)
    except psutil.Error as exc:
        errors.append(f"num_fds unavailable: {exc}")

    try:
        open_handle_count = _process_open_handle_count(process)
    except psutil.Error as exc:
        errors.append(f"num_handles unavailable: {exc}")

    try:
        fd_limit_soft, fd_limit_hard = _process_fd_limits(process)
    except psutil.Error as exc:
        errors.append(f"fd limit unavailable: {exc}")

    try:
        connections = process.net_connections(kind="inet")
    except psutil.Error as exc:
        connections = []
        errors.append(f"net_connections unavailable: {exc}")

    connections_by_status: dict[str, int] = {}
    connections_by_protocol: dict[str, int] = {}
    connections_by_local_port: dict[str, int] = {}

    for conn in connections:
        _increment(connections_by_status, conn.status or "NONE")
        _increment(connections_by_protocol, _connection_protocol(conn))
        local_port = _connection_local_port(conn)
        if local_port is not None:
            _increment(connections_by_local_port, local_port)

    fd_usage_ratio = None
    if open_fd_count is not None and fd_limit_soft:
        fd_usage_ratio = round(open_fd_count / fd_limit_soft, 4)

    status = "partial" if errors else "ok"
    return FileDescriptorInfo(
        pid=process.pid,
        open_fd_count=open_fd_count,
        open_handle_count=open_handle_count,
        fd_limit_soft=fd_limit_soft,
        fd_limit_hard=fd_limit_hard,
        fd_usage_ratio=fd_usage_ratio,
        connection_count=len(connections),
        connections_by_status=dict(sorted(connections_by_status.items())),
        connections_by_protocol=dict(sorted(connections_by_protocol.items())),
        connections_by_local_port=dict(sorted(connections_by_local_port.items())),
        status=status,
        error="; ".join(errors),
    )


def collect_verification_ffprobe_info() -> RuntimeToolInfo:
    return _collect_runtime_tool_info(
        name="ffprobe",
        configured_binary=fast_domain_config.assets.verification_ffprobe_binary,
        version_args=["-version"],
        minimum_version=FFMPEG_MINIMUM_VERSION,
    )


def collect_youtube_download_info() -> YoutubeDownloadInfo:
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
            minimum_version=FFMPEG_MINIMUM_VERSION,
        ),
        _collect_runtime_tool_info(
            name="ffprobe",
            configured_binary=getattr(
                assets_config,
                "youtube_download_ffprobe_binary",
                "ffprobe",
            ),
            version_args=["-version"],
            minimum_version=FFMPEG_MINIMUM_VERSION,
        ),
    ]

    if not enabled:
        status = "disabled"
    elif all(tool.status == "ok" for tool in tools):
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
        return (
            cached[1],
            cached[2],
            cached[3],
            (time.perf_counter() - phase_start) * 1000,
        )

    total_size, file_count = await asyncio.to_thread(_collect_directory_stats, path_str)
    refresh_at = time.time() + _FS_STATS_CACHE_TTL_SECONDS
    _fs_stats_cache[path_str] = (now, total_size, file_count, refresh_at)
    return (
        total_size,
        file_count,
        refresh_at,
        (time.perf_counter() - phase_start) * 1000,
    )


async def _collect_asset_info_with_phase_async(
    session: AsyncSession | None,
    *,
    include_assets_fs: bool,
) -> tuple[AssetInfo, float, float]:
    upload_root = (
        fast_domain_config.files.resolve_upload_kind_path(
            fast_domain_config.data_path,
            "asset",
        )
        or ""
    )

    (
        filesystem_size,
        file_count,
        filesystem_refresh_at,
        filesystem_elapsed_ms,
    ) = await _collect_directory_stats_async(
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
        asset_info.filesystem_cache_refresh_at = _format_refresh_at(
            filesystem_refresh_at
        )
        asset_info.youtube_download = collect_youtube_download_info()
        return (
            asset_info,
            filesystem_elapsed_ms,
            (time.perf_counter() - assets_start) * 1000,
        )

    asset_info = AssetInfo(
        enabled=True,
        upload_root=upload_root,
        filesystem_size_bytes=filesystem_size,
        filesystem_size_text=format_size(filesystem_size),
        filesystem_file_count=file_count,
        filesystem_cache_refresh_at=_format_refresh_at(filesystem_refresh_at),
        youtube_download=collect_youtube_download_info(),
        status="ok",
    )
    return (
        asset_info,
        filesystem_elapsed_ms,
        (time.perf_counter() - assets_start) * 1000,
    )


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
    task_log_count = (
        await _collect_task_log_count_async(session)
        if fast_domain_config.tasks.enable
        else None
    )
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

    (
        asset_info,
        assets_filesystem_elapsed_ms,
        assets_elapsed_ms,
    ) = await _collect_asset_info_with_phase_async(
        session,
        include_assets_fs=include_assets_fs,
    )

    total_elapsed_ms = (time.perf_counter() - total_start) * 1000
    logger.info(
        "endpoint=/info phase=task_log_count elapsed_ms=%.2f", task_log_count_elapsed_ms
    )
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
        task_log_count=(
            _collect_task_log_count_sync()
            if fast_domain_config.tasks.enable
            else None
        ),
    )
    database_info = _collect_database_info_sync()
    asset_info = _empty_asset_info(
        enabled=bool(fast_domain_config.assets.enable),
        upload_root=fast_domain_config.files.resolve_upload_kind_path(
            fast_domain_config.data_path,
            "asset",
        )
        or "",
        status="disabled" if not fast_domain_config.assets.enable else "ok",
        error="",
    )
    filesystem_size, file_count = _collect_directory_stats(asset_info.upload_root)
    asset_info.filesystem_size_bytes = filesystem_size
    asset_info.filesystem_size_text = format_size(filesystem_size)
    asset_info.filesystem_file_count = file_count
    asset_info.youtube_download = collect_youtube_download_info()

    return RuntimeInfo(
        response_cache_refresh_at=None,
        app=app_info,
        database=database_info,
        assets=asset_info,
    )
