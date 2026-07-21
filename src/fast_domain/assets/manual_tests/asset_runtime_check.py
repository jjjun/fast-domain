"""Runtime-oriented asset verification/purge helper.

This helper is intentionally operational rather than a pytest replacement.
It helps confirm that a local environment can:
1. resolve the configured ffprobe binary
2. verify real stored audio/video assets
3. resolve YouTube download helper binaries when enabled
4. purge soft-deleted assets and remove their backing files
"""

from __future__ import annotations

import argparse
import importlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable

DEFAULT_RUNTIME_CONFIG_HOOK = "fast_domain.config_hook:hook_config_runtime_check"
DEFAULT_PROJECT_CONFIG_HOOKS = {
    "fast_domain.config_hook",
    "fast_domain.config_hook:hook_config",
}
FILE_BACKED_TYPES = {"audio", "image", "video"}
VERIFY_SUPPORTED_TYPES = {"audio", "video"}
YT_DLP_STALE_VERSION_DAYS = 90


@dataclass(frozen=True)
class AssetRow:
    asset_id: int
    asset_type: str
    title: str
    storage_path: str
    is_deleted: bool
    verification_status: str


@dataclass(frozen=True)
class RuntimeContext:
    config: Any
    get_reusable_sync_transaction: Callable[[], Any]
    asset_item_model: Any
    asset_purge_service: Any
    execute_verify_assets: Callable[..., dict[str, Any]]


@dataclass(frozen=True)
class BootstrapContext:
    base: Any
    get_sync_engine: Callable[[], Any]
    repom_config: Any


_RUNTIME_CONTEXT: RuntimeContext | None = None
_BOOTSTRAP_CONTEXT: BootstrapContext | None = None


def _ensure_runtime_hook_env() -> str:
    hook_path = os.environ.get("CONFIG_HOOK", "").strip()
    if hook_path and hook_path not in DEFAULT_PROJECT_CONFIG_HOOKS:
        return hook_path

    os.environ["CONFIG_HOOK"] = DEFAULT_RUNTIME_CONFIG_HOOK
    return DEFAULT_RUNTIME_CONFIG_HOOK


def _import_module(module_path: str) -> Any:
    return importlib.import_module(module_path)


def _get_runtime_context() -> RuntimeContext:
    global _RUNTIME_CONTEXT

    if _RUNTIME_CONTEXT is not None:
        return _RUNTIME_CONTEXT

    _ensure_runtime_hook_env()

    database_module = _import_module("repom.database")
    asset_item_module = _import_module("fast_domain.assets.models.asset_item")
    purge_module = _import_module("fast_domain.assets.services.asset_purge_service")
    task_module = _import_module("fast_domain.assets.tasks.assets.verification")
    config_module = _import_module("fast_domain.config")

    _RUNTIME_CONTEXT = RuntimeContext(
        config=config_module.config,
        get_reusable_sync_transaction=database_module.get_reusable_sync_transaction,
        asset_item_model=asset_item_module.AssetItemModel,
        asset_purge_service=purge_module.AssetPurgeService,
        execute_verify_assets=task_module._execute_verify_assets,
    )
    return _RUNTIME_CONTEXT


def _get_bootstrap_context() -> BootstrapContext:
    global _BOOTSTRAP_CONTEXT

    if _BOOTSTRAP_CONTEXT is not None:
        return _BOOTSTRAP_CONTEXT

    _ensure_runtime_hook_env()

    database_module = _import_module("repom.database")
    repom_config_module = _import_module("repom.config")
    _BOOTSTRAP_CONTEXT = BootstrapContext(
        base=database_module.Base,
        get_sync_engine=database_module.get_sync_engine,
        repom_config=repom_config_module.config,
    )
    return _BOOTSTRAP_CONTEXT


def _import_bootstrap_models() -> None:
    _ensure_runtime_hook_env()
    _import_module("fast_domain.auth.models")
    _import_module("fast_domain.invoke.models")
    _import_module("fast_domain.assets.models")


def _normalize_asset_type(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _normalize_verification_status(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _format_runtime_db_error(exc: Exception) -> str:
    return (
        "Database is not ready for asset-runtime-check. "
        "Run `asset-runtime-check bootstrap` (or "
        "`python -m fast_domain.assets.manual_tests.asset_runtime_check bootstrap`) "
        "after enabling the standalone SQLite hook."
        f" Original error: {exc}"
    )


def _is_runtime_db_error(exc: Exception) -> bool:
    from sqlalchemy.exc import NoSuchTableError, OperationalError, ProgrammingError

    return isinstance(exc, (NoSuchTableError, OperationalError, ProgrammingError))


def _parse_asset_ids(raw_value: str | None) -> list[int]:
    if raw_value is None or not str(raw_value).strip():
        return []
    parsed: list[int] = []
    for chunk in str(raw_value).split(","):
        value = chunk.strip()
        if not value:
            continue
        asset_id = int(value)
        if asset_id <= 0:
            raise ValueError("asset_ids must contain positive integers")
        parsed.append(asset_id)
    return parsed


def _collect_assets(*, include_deleted: bool, only_file_backed: bool) -> list[AssetRow]:
    runtime = _get_runtime_context()
    asset_item_model = runtime.asset_item_model

    rows: list[AssetRow] = []
    with runtime.get_reusable_sync_transaction() as session:
        query = session.query(asset_item_model).order_by(asset_item_model.id.asc())
        if not include_deleted:
            query = query.filter(asset_item_model.deleted_at.is_(None))
        assets = query.all()

        for asset in assets:
            asset_type = _normalize_asset_type(asset.type)
            if only_file_backed and asset_type not in FILE_BACKED_TYPES:
                continue
            rows.append(
                AssetRow(
                    asset_id=asset.id,
                    asset_type=asset_type,
                    title=asset.title,
                    storage_path=asset.storage_path,
                    is_deleted=bool(asset.deleted_at),
                    verification_status=_normalize_verification_status(asset.verification_status),
                )
            )
    return rows


def _yt_dlp_version(binary_path: str) -> str:
    try:
        completed = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"ERROR: {exc}"
    output = completed.stdout.strip() or completed.stderr.strip()
    if completed.returncode != 0:
        return f"ERROR: {output or f'exit code {completed.returncode}'}"
    return output.splitlines()[0] if output else "UNKNOWN"


def _yt_dlp_version_age_days(version: str, *, today: date | None = None) -> int | None:
    try:
        version_date = datetime.strptime(version, "%Y.%m.%d").date()
    except ValueError:
        return None
    return ((today or date.today()) - version_date).days


def print_runtime_info() -> None:
    runtime = _get_runtime_context()
    assets_config = runtime.config.assets
    ffprobe_binary = assets_config.verification_ffprobe_binary
    ffprobe_resolved = shutil.which(ffprobe_binary)
    youtube_download_enabled = getattr(assets_config, "youtube_download_enabled", False)
    yt_dlp_binary = getattr(assets_config, "youtube_download_ytdlp_binary", "yt-dlp")
    yt_dlp_resolved = shutil.which(yt_dlp_binary)
    ffmpeg_binary = getattr(assets_config, "youtube_download_ffmpeg_binary", "ffmpeg")
    print("[Asset Runtime]")
    print(f"  config_hook         : {_ensure_runtime_hook_env()}")
    print(f"  data_path           : {runtime.config.data_path}")
    print(
        "  upload_root         : "
        f"{runtime.config.files.resolve_upload_path(runtime.config.data_path)}"
    )
    print(f"  ffprobe_binary      : {ffprobe_binary}")
    print(f"  ffprobe_resolved    : {ffprobe_resolved or 'NOT FOUND'}")
    print(f"  youtube_download    : {youtube_download_enabled}")
    print(
        "  yt_dlp_binary       : "
        f"{yt_dlp_binary}"
    )
    print(
        "  yt_dlp_resolved     : "
        f"{yt_dlp_resolved or 'NOT FOUND'}"
    )
    if yt_dlp_resolved:
        yt_dlp_version = _yt_dlp_version(yt_dlp_resolved)
        print(f"  yt_dlp_version      : {yt_dlp_version}")
        version_age_days = _yt_dlp_version_age_days(yt_dlp_version)
        if version_age_days is not None and version_age_days > YT_DLP_STALE_VERSION_DAYS:
            print(
                "  WARNING             : yt-dlp is "
                f"{version_age_days} days old; update it before YouTube downloads"
            )
    print(
        "  ffmpeg_binary       : "
        f"{ffmpeg_binary}"
    )
    print(
        "  ffmpeg_resolved     : "
        f"{shutil.which(ffmpeg_binary) or 'NOT FOUND'}"
    )
    print(f"  purge_retention_days: {assets_config.purge_retention_days}")
    print(
        "  verify_supported    : "
        + ", ".join(sorted(VERIFY_SUPPORTED_TYPES))
    )


def print_assets(*, include_deleted: bool, only_file_backed: bool) -> None:
    rows = _collect_assets(include_deleted=include_deleted, only_file_backed=only_file_backed)
    print(f"[Asset List] count={len(rows)}")
    for row in rows:
        deleted_label = "deleted" if row.is_deleted else "active"
        print(
            f"  id={row.asset_id} type={row.asset_type} status={deleted_label} "
            f"verify={row.verification_status} path={row.storage_path} title={row.title}"
        )


def run_verify(*, asset_ids: list[int], limit: int | None, mode: str) -> int:
    runtime = _get_runtime_context()
    result = runtime.execute_verify_assets(
        asset_ids or None,
        limit=limit,
        mode=mode,
        source="runtime_check",
    )
    print("[Verify Result]")
    print(f"  mode          : {result['mode']}")
    print(f"  verified_count: {result['verified_count']}")
    print(f"  failed_count  : {result['failed_count']}")
    for item in result["results"]:
        print(
            f"  asset_id={item['asset_id']} status={item['status']} "
            f"updated={','.join(item['updated_fields']) or '-'} error={item['error'] or '-'}"
        )
    return 0 if result["failed_count"] == 0 else 1


def run_purge(*, asset_id: int, prepare: bool) -> int:
    runtime = _get_runtime_context()
    asset_item_model = runtime.asset_item_model

    with runtime.get_reusable_sync_transaction() as session:
        asset = session.get(asset_item_model, asset_id)
        if asset is None:
            print(f"Asset not found: {asset_id}", file=sys.stderr)
            return 1

        service = runtime.asset_purge_service(session=session)
        if prepare:
            asset.deleted_at = datetime.now() - timedelta(days=service.retention_days + 1)
            session.flush()

        result = service.purge_asset(asset_id)

    print("[Purge Result]")
    print(f"  asset_id    : {result.asset_id}")
    print(f"  status      : {result.status}")
    print(f"  file_deleted: {result.file_deleted}")
    return 0 if result.status in {"purged", "already_purged"} else 1


def run_bootstrap() -> int:
    bootstrap = _get_bootstrap_context()
    _import_bootstrap_models()

    engine = bootstrap.get_sync_engine()
    try:
        bootstrap.base.metadata.create_all(bind=engine)
    finally:
        dispose = getattr(engine, "dispose", None)
        if callable(dispose):
            dispose()

    print("[Bootstrap]")
    print("  status              : completed")
    print(f"  config_hook         : {_ensure_runtime_hook_env()}")
    print(f"  db_url              : {bootstrap.repom_config.db_url}")
    print(f"  sqlite_db_file      : {bootstrap.repom_config.sqlite.db_file_path}")
    print("  note                : runtime-check helper only; not a migration replacement")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check asset verify/purge behavior in the current runtime environment."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("info", help="Show ffprobe and upload-path runtime information")
    subparsers.add_parser("bootstrap", help="Create the minimum standalone SQLite schema")

    list_parser = subparsers.add_parser("list", help="List assets that can be used for manual checks")
    list_parser.add_argument("--include-deleted", action="store_true")
    list_parser.add_argument("--all-types", action="store_true")

    verify_parser = subparsers.add_parser("verify", help="Run asset verification")
    verify_parser.add_argument("--asset-ids", help="Comma-separated asset IDs")
    verify_parser.add_argument("--limit", type=int, default=None)
    verify_parser.add_argument(
        "--mode",
        choices=["pending", "failed", "stale", "all"],
        default="pending",
    )

    purge_parser = subparsers.add_parser("purge", help="Run asset purge for one asset")
    purge_parser.add_argument("--asset-id", type=int, required=True)
    purge_parser.add_argument(
        "--prepare",
        action="store_true",
        help="Mark the asset as soft-deleted beyond retention before purge",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    try:
        if args.command == "info":
            print_runtime_info()
            return 0
        if args.command == "bootstrap":
            return run_bootstrap()
        if args.command == "list":
            print_assets(
                include_deleted=args.include_deleted,
                only_file_backed=not args.all_types,
            )
            return 0
        if args.command == "verify":
            return run_verify(
                asset_ids=_parse_asset_ids(args.asset_ids),
                limit=args.limit,
                mode=args.mode,
            )
        if args.command == "purge":
            return run_purge(asset_id=args.asset_id, prepare=args.prepare)
    except Exception as exc:
        if _is_runtime_db_error(exc):
            print(_format_runtime_db_error(exc), file=sys.stderr)
            return 1
        raise

    parser.error("Unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
