from __future__ import annotations

from pydantic import BaseModel, Field


class AppInfoResponse(BaseModel):
    root_path: str
    data_path: str
    tasks_enabled: bool
    assets_enabled: bool
    auth_enabled: bool
    arq_enabled: bool


class DatabaseInfoResponse(BaseModel):
    backend: str
    target: str
    size_bytes: int | None
    size_text: str
    status: str
    error: str = ""


class AssetInfoResponse(BaseModel):
    enabled: bool
    upload_root: str
    filesystem_size_bytes: int
    filesystem_size_text: str
    filesystem_file_count: int
    logical_total_size_bytes: int
    logical_total_size_text: str
    active_total_size_bytes: int
    active_total_size_text: str
    deleted_total_size_bytes: int
    deleted_total_size_text: str
    by_type: dict[str, int] = Field(default_factory=dict)
    status: str
    error: str = ""


class RuntimeInfoResponse(BaseModel):
    app: AppInfoResponse
    database: DatabaseInfoResponse
    assets: AssetInfoResponse
