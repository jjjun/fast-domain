from __future__ import annotations

from pydantic import BaseModel, Field


class AppInfoResponse(BaseModel):
    root_path: str
    data_path: str
    tasks_enabled: bool
    assets_enabled: bool
    auth_enabled: bool
    arq_enabled: bool
    task_log_count: int | None


class DatabaseInfoResponse(BaseModel):
    backend: str
    target: str
    size_bytes: int | None
    size_text: str
    status: str
    error: str = ""


class RuntimeToolInfoResponse(BaseModel):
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


class YoutubeDownloadInfoResponse(BaseModel):
    enabled: bool
    status: str
    tools: list[RuntimeToolInfoResponse] = Field(default_factory=list)


class AssetInfoResponse(BaseModel):
    enabled: bool
    upload_root: str
    filesystem_size_bytes: int
    filesystem_size_text: str
    filesystem_file_count: int
    filesystem_cache_refresh_at: str | None = None
    youtube_download: YoutubeDownloadInfoResponse = Field(
        default_factory=lambda: YoutubeDownloadInfoResponse(
            enabled=False,
            status="disabled",
        )
    )
    status: str
    error: str = ""


class RuntimeInfoResponse(BaseModel):
    response_cache_refresh_at: str | None = None
    app: AppInfoResponse
    database: DatabaseInfoResponse
    assets: AssetInfoResponse


class FileDescriptorInfoResponse(BaseModel):
    pid: int
    open_fd_count: int | None
    open_handle_count: int | None
    fd_limit_soft: int | None
    fd_limit_hard: int | None
    fd_usage_ratio: float | None
    connection_count: int
    connections_by_status: dict[str, int] = Field(default_factory=dict)
    connections_by_protocol: dict[str, int] = Field(default_factory=dict)
    connections_by_local_port: dict[str, int] = Field(default_factory=dict)
    status: str
    error: str = ""
