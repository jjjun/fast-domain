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
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

DEFAULT_RUNTIME_CONFIG_HOOK = "fast_domain.config_hook:hook_config_runtime_check"
DEFAULT_PROJECT_CONFIG_HOOKS = {
    "fast_domain.config_hook",
    "fast_domain.config_hook:hook_config",
}
FILE_BACKED_TYPES = {"audio", "image", "video"}
VERIFY_SUPPORTED_TYPES = {"audio", "video"}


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
    collect_verification_ffprobe_info: Callable[[], Any]
    collect_youtube_download_info: Callable[[], Any]
    yt_dlp_stale_version_days: int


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
    runtime_info_module = _import_module("fast_domain.info.service")

    _RUNTIME_CONTEXT = RuntimeContext(
        config=config_module.config,
        get_reusable_sync_transaction=database_module.get_reusable_sync_transaction,
        asset_item_model=asset_item_module.AssetItemModel,
        asset_purge_service=purge_module.AssetPurgeService,
        execute_verify_assets=task_module._execute_verify_assets,
        collect_verification_ffprobe_info=runtime_info_module.collect_verification_ffprobe_info,
        collect_youtube_download_info=runtime_info_module.collect_youtube_download_info,
        yt_dlp_stale_version_days=runtime_info_module.YT_DLP_STALE_VERSION_DAYS,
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


def _mask_db_url(db_url: Any) -> str:
    """Render a database URL for display without its password or query parameters."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        url = make_url(str(db_url))
    except ArgumentError:
        return "<unparseable database URL>"
    return url.set(query={}).render_as_string(hide_password=True)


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


def print_runtime_info(*, json_output: bool = False) -> None:
    runtime = _get_runtime_context()
    assets_config = runtime.config.assets
    youtube_download_info = runtime.collect_youtube_download_info()
    if json_output:
        print(json.dumps(asdict(youtube_download_info)))
        return

    verification_ffprobe_info = runtime.collect_verification_ffprobe_info()
    tools_by_name = {tool.name: tool for tool in youtube_download_info.tools}
    yt_dlp = tools_by_name["yt-dlp"]
    node = tools_by_name.get("node")
    ejs = tools_by_name.get("yt-dlp-ejs")
    po_token_plugin = tools_by_name.get("bgutil-ytdlp-pot-provider")
    po_token_server = tools_by_name.get("bgutil-ytdlp-pot-provider-server")
    ffmpeg = tools_by_name["ffmpeg"]
    youtube_ffprobe = tools_by_name["ffprobe"]
    print("[Asset Runtime]")
    print(f"  config_hook         : {_ensure_runtime_hook_env()}")
    print(f"  data_path           : {runtime.config.data_path}")
    print(
        "  upload_root         : "
        f"{runtime.config.files.resolve_upload_path(runtime.config.data_path)}"
    )
    print(f"  ffprobe_binary      : {verification_ffprobe_info.configured_binary}")
    print(f"  ffprobe_resolved    : {verification_ffprobe_info.resolved_path or 'NOT FOUND'}")
    print(f"  ffprobe_version     : {verification_ffprobe_info.version or 'UNKNOWN'}")
    print(f"  youtube_download    : {youtube_download_info.enabled}")
    print(
        "  yt_dlp_binary       : "
        f"{yt_dlp.configured_binary}"
    )
    print(
        "  yt_dlp_resolved     : "
        f"{yt_dlp.resolved_path or 'NOT FOUND'}"
    )
    print(f"  yt_dlp_version      : {yt_dlp.version or 'UNKNOWN'}")
    print(f"  js_runtime_binary   : {node.configured_binary if node else 'NOT CONFIGURED'}")
    print(f"  js_runtime_resolved : {node.resolved_path if node and node.resolved_path else 'NOT FOUND'}")
    print(f"  js_runtime_version  : {node.version if node and node.version else 'UNKNOWN'}")
    print(f"  ejs_solver_version  : {ejs.version if ejs and ejs.version else 'NOT FOUND'}")
    if po_token_plugin or po_token_server:
        print(
            "  po_token_plugin     : "
            f"{po_token_plugin.status if po_token_plugin else 'NOT CONFIGURED'}"
        )
        print(
            "  po_token_provider   : "
            f"{po_token_server.status if po_token_server else 'NOT CONFIGURED'}"
        )
    if (
        yt_dlp.version_age_days is not None
        and yt_dlp.version_age_days > runtime.yt_dlp_stale_version_days
    ):
        print(
            "  WARNING             : yt-dlp is "
            f"{yt_dlp.version_age_days} days old; update it before YouTube downloads"
        )
    print(
        "  ffmpeg_binary       : "
        f"{ffmpeg.configured_binary}"
    )
    print(
        "  ffmpeg_resolved     : "
        f"{ffmpeg.resolved_path or 'NOT FOUND'}"
    )
    print(f"  ffmpeg_version      : {ffmpeg.version or 'UNKNOWN'}")
    if getattr(ffmpeg, "status", "") == "below_minimum_version":
        print(
            "  WARNING             : ffmpeg is below the supported minimum "
            f"{getattr(ffmpeg, 'minimum_version', None)}"
        )
    print(f"  yt_ffprobe_binary   : {youtube_ffprobe.configured_binary}")
    print(
        "  yt_ffprobe_resolved : "
        f"{youtube_ffprobe.resolved_path or 'NOT FOUND'}"
    )
    print(f"  yt_ffprobe_version  : {youtube_ffprobe.version or 'UNKNOWN'}")
    if getattr(youtube_ffprobe, "status", "") == "below_minimum_version":
        print(
            "  WARNING             : ffprobe is below the supported minimum "
            f"{getattr(youtube_ffprobe, 'minimum_version', None)}"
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
            asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=service.retention_days + 1)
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
    print(f"  db_url              : {_mask_db_url(bootstrap.repom_config.db_url)}")
    print(f"  sqlite_db_file      : {bootstrap.repom_config.sqlite.db_file_path}")
    print("  note                : runtime-check helper only; not a migration replacement")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check asset verify/purge behavior in the current runtime environment."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    info_parser = subparsers.add_parser(
        "info", help="Show ffprobe and upload-path runtime information"
    )
    info_parser.add_argument("--json", action="store_true", help="Emit tool readiness as JSON")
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
            print_runtime_info(json_output=args.json)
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
