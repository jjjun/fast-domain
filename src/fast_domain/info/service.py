from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.config import config as fast_domain_config
from fast_domain.logging import get_logger

logger = get_logger(__name__)

_FS_STATS_CACHE_TTL_SECONDS = 60.0
_fs_stats_cache: dict[str, tuple[float, int, int]] = {}


@dataclass
class DatabaseInfo:
    backend: str
    target: str
    size_bytes: int | None
    size_text: str
    status: str
    error: str = ""


@dataclass
class AssetInfo:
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
    by_type: dict[str, int] = field(default_factory=dict)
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


@dataclass
class RuntimeInfo:
    app: AppInfo
    database: DatabaseInfo
    assets: AssetInfo

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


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


async def _collect_database_info_async(session: AsyncSession | None) -> DatabaseInfo:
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
        logical_total_size_bytes=0,
        logical_total_size_text=format_size(0),
        active_total_size_bytes=0,
        active_total_size_text=format_size(0),
        deleted_total_size_bytes=0,
        deleted_total_size_text=format_size(0),
        by_type={asset_type.value: 0 for asset_type in AssetType},
        status=status,
        error=error,
    )


async def _collect_asset_info_async(session: AsyncSession | None) -> AssetInfo:
    upload_root = fast_domain_config.files.resolve_upload_kind_path(
        fast_domain_config.data_path,
        "asset",
    ) or ""
    filesystem_size, file_count = _collect_directory_stats(upload_root)

    if not fast_domain_config.assets.enable:
        asset_info = _empty_asset_info(
            enabled=False,
            upload_root=upload_root,
            status="disabled",
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        return asset_info

    if session is None:
        asset_info = _empty_asset_info(
            enabled=True,
            upload_root=upload_root,
            status="unavailable",
            error="Async session is not available",
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        return asset_info

    try:
        total_result = await session.execute(
            select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0))
        )
        active_result = await session.execute(
            select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0)).where(
                AssetItemModel.deleted_at.is_(None)
            )
        )
        deleted_result = await session.execute(
            select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0)).where(
                AssetItemModel.deleted_at.is_not(None)
            )
        )
        by_type_result = await session.execute(
            select(
                AssetItemModel.type,
                func.coalesce(func.sum(AssetItemModel.size_bytes), 0),
            ).group_by(AssetItemModel.type)
        )
    except Exception as exc:
        asset_info = _empty_asset_info(
            enabled=True,
            upload_root=upload_root,
            status="unavailable",
            error=str(exc),
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        return asset_info

    by_type = {asset_type.value: 0 for asset_type in AssetType}
    for asset_type, total in by_type_result.all():
        key = asset_type.value if isinstance(asset_type, AssetType) else str(asset_type)
        by_type[key] = int(total or 0)

    logical_total = int(total_result.scalar_one() or 0)
    active_total = int(active_result.scalar_one() or 0)
    deleted_total = int(deleted_result.scalar_one() or 0)
    return AssetInfo(
        enabled=True,
        upload_root=upload_root,
        filesystem_size_bytes=filesystem_size,
        filesystem_size_text=format_size(filesystem_size),
        filesystem_file_count=file_count,
        logical_total_size_bytes=logical_total,
        logical_total_size_text=format_size(logical_total),
        active_total_size_bytes=active_total,
        active_total_size_text=format_size(active_total),
        deleted_total_size_bytes=deleted_total,
        deleted_total_size_text=format_size(deleted_total),
        by_type=by_type,
        status="ok",
    )


async def _collect_directory_stats_async(
    path_str: str,
    *,
    include_assets_fs: bool,
) -> tuple[int, int, float]:
    phase_start = time.perf_counter()
    if not include_assets_fs:
        return 0, 0, (time.perf_counter() - phase_start) * 1000

    now = time.monotonic()
    cached = _fs_stats_cache.get(path_str)
    if cached and (now - cached[0]) < _FS_STATS_CACHE_TTL_SECONDS:
        return cached[1], cached[2], (time.perf_counter() - phase_start) * 1000

    total_size, file_count = await asyncio.to_thread(_collect_directory_stats, path_str)
    _fs_stats_cache[path_str] = (now, total_size, file_count)
    return total_size, file_count, (time.perf_counter() - phase_start) * 1000


async def _collect_asset_info_with_phase_async(
    session: AsyncSession | None,
    *,
    include_assets_fs: bool,
) -> tuple[AssetInfo, float, float]:
    upload_root = fast_domain_config.files.resolve_upload_kind_path(
        fast_domain_config.data_path,
        "asset",
    ) or ""

    filesystem_size, file_count, filesystem_elapsed_ms = await _collect_directory_stats_async(
        upload_root,
        include_assets_fs=include_assets_fs,
    )

    assets_start = time.perf_counter()

    if not fast_domain_config.assets.enable:
        asset_info = _empty_asset_info(
            enabled=False,
            upload_root=upload_root,
            status="disabled",
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        return asset_info, filesystem_elapsed_ms, (time.perf_counter() - assets_start) * 1000

    if session is None:
        asset_info = _empty_asset_info(
            enabled=True,
            upload_root=upload_root,
            status="unavailable",
            error="Async session is not available",
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        return asset_info, filesystem_elapsed_ms, (time.perf_counter() - assets_start) * 1000

    try:
        total_result = await session.execute(
            select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0))
        )
        active_result = await session.execute(
            select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0)).where(
                AssetItemModel.deleted_at.is_(None)
            )
        )
        deleted_result = await session.execute(
            select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0)).where(
                AssetItemModel.deleted_at.is_not(None)
            )
        )
        by_type_result = await session.execute(
            select(
                AssetItemModel.type,
                func.coalesce(func.sum(AssetItemModel.size_bytes), 0),
            ).group_by(AssetItemModel.type)
        )
    except Exception as exc:
        asset_info = _empty_asset_info(
            enabled=True,
            upload_root=upload_root,
            status="unavailable",
            error=str(exc),
        )
        asset_info.filesystem_size_bytes = filesystem_size
        asset_info.filesystem_size_text = format_size(filesystem_size)
        asset_info.filesystem_file_count = file_count
        return asset_info, filesystem_elapsed_ms, (time.perf_counter() - assets_start) * 1000

    by_type = {asset_type.value: 0 for asset_type in AssetType}
    for asset_type, total in by_type_result.all():
        key = asset_type.value if isinstance(asset_type, AssetType) else str(asset_type)
        by_type[key] = int(total or 0)

    logical_total = int(total_result.scalar_one() or 0)
    active_total = int(active_result.scalar_one() or 0)
    deleted_total = int(deleted_result.scalar_one() or 0)
    asset_info = AssetInfo(
        enabled=True,
        upload_root=upload_root,
        filesystem_size_bytes=filesystem_size,
        filesystem_size_text=format_size(filesystem_size),
        filesystem_file_count=file_count,
        logical_total_size_bytes=logical_total,
        logical_total_size_text=format_size(logical_total),
        active_total_size_bytes=active_total,
        active_total_size_text=format_size(active_total),
        deleted_total_size_bytes=deleted_total,
        deleted_total_size_text=format_size(deleted_total),
        by_type=by_type,
        status="ok",
    )
    return asset_info, filesystem_elapsed_ms, (time.perf_counter() - assets_start) * 1000


async def collect_runtime_info(
    session: AsyncSession | None = None,
    *,
    include_assets_fs: bool = True,
) -> RuntimeInfo:
    total_start = time.perf_counter()
    app_info = AppInfo(
        root_path=str(fast_domain_config.root_path),
        data_path=str(fast_domain_config.data_path),
        tasks_enabled=bool(fast_domain_config.tasks.enable),
        assets_enabled=bool(fast_domain_config.assets.enable),
        auth_enabled=bool(fast_domain_config.auth.enable),
        arq_enabled=bool(fast_domain_config.arq.enable),
    )

    database_start = time.perf_counter()
    database_info = await _collect_database_info_async(session)
    database_elapsed_ms = (time.perf_counter() - database_start) * 1000

    asset_info, assets_filesystem_elapsed_ms, assets_elapsed_ms = await _collect_asset_info_with_phase_async(
        session,
        include_assets_fs=include_assets_fs,
    )

    total_elapsed_ms = (time.perf_counter() - total_start) * 1000
    logger.info("endpoint=/info phase=database elapsed_ms=%.2f", database_elapsed_ms)
    logger.info(
        "endpoint=/info phase=assets_filesystem elapsed_ms=%.2f",
        assets_filesystem_elapsed_ms,
    )
    logger.info("endpoint=/info phase=assets elapsed_ms=%.2f", assets_elapsed_ms)
    logger.info("endpoint=/info phase=total elapsed_ms=%.2f", total_elapsed_ms)

    return RuntimeInfo(app=app_info, database=database_info, assets=asset_info)


def collect_runtime_info_sync() -> RuntimeInfo:
    app_info = AppInfo(
        root_path=str(fast_domain_config.root_path),
        data_path=str(fast_domain_config.data_path),
        tasks_enabled=bool(fast_domain_config.tasks.enable),
        assets_enabled=bool(fast_domain_config.assets.enable),
        auth_enabled=bool(fast_domain_config.auth.enable),
        arq_enabled=bool(fast_domain_config.arq.enable),
    )
    database_info = _collect_database_info_sync()
    asset_info = _empty_asset_info(
        enabled=bool(fast_domain_config.assets.enable),
        upload_root=fast_domain_config.files.resolve_upload_kind_path(
            fast_domain_config.data_path,
            "asset",
        ) or "",
        status="disabled" if not fast_domain_config.assets.enable else "unavailable",
        error="" if not fast_domain_config.assets.enable else "Use API or async context for logical asset stats",
    )
    filesystem_size, file_count = _collect_directory_stats(asset_info.upload_root)
    asset_info.filesystem_size_bytes = filesystem_size
    asset_info.filesystem_size_text = format_size(filesystem_size)
    asset_info.filesystem_file_count = file_count

    if fast_domain_config.assets.enable:
        from repom.database import _db_manager

        try:
            with _db_manager.get_sync_transaction() as session:
                logical_total = int(
                    session.execute(
                        select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0))
                    ).scalar_one()
                )
                active_total = int(
                    session.execute(
                        select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0)).where(
                            AssetItemModel.deleted_at.is_(None)
                        )
                    ).scalar_one()
                )
                deleted_total = int(
                    session.execute(
                        select(func.coalesce(func.sum(AssetItemModel.size_bytes), 0)).where(
                            AssetItemModel.deleted_at.is_not(None)
                        )
                    ).scalar_one()
                )
                by_type_result = session.execute(
                    select(
                        AssetItemModel.type,
                        func.coalesce(func.sum(AssetItemModel.size_bytes), 0),
                    ).group_by(AssetItemModel.type)
                )
                by_type_rows = by_type_result.all()
            by_type = {asset_type.value: 0 for asset_type in AssetType}
            for asset_type, total in by_type_rows:
                key = asset_type.value if isinstance(asset_type, AssetType) else str(asset_type)
                by_type[key] = int(total or 0)

            asset_info.logical_total_size_bytes = logical_total
            asset_info.logical_total_size_text = format_size(logical_total)
            asset_info.active_total_size_bytes = active_total
            asset_info.active_total_size_text = format_size(active_total)
            asset_info.deleted_total_size_bytes = deleted_total
            asset_info.deleted_total_size_text = format_size(deleted_total)
            asset_info.by_type = by_type
            asset_info.status = "ok"
            asset_info.error = ""
        except Exception as exc:
            asset_info.status = "unavailable"
            asset_info.error = str(exc)

    return RuntimeInfo(app=app_info, database=database_info, assets=asset_info)
