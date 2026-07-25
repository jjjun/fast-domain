from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from repom.diagnostics.database_info import DatabaseInfo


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
        default_factory=lambda: YoutubeDownloadInfo(enabled=False, status="disabled")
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
