"""Runtime-oriented asset verification/purge helper.

This script is intentionally operational rather than a pytest replacement.
It helps confirm that a local environment can:
1. resolve the configured ffprobe binary
2. verify real stored audio/video assets
3. purge soft-deleted assets and remove their backing files
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta

from repom.database import get_reusable_sync_transaction

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.assets.tasks.assets import _execute_verify_assets
from fast_domain.config import config as fast_domain_config


FILE_BACKED_TYPES = {
    AssetType.AUDIO,
    AssetType.VIDEO,
    AssetType.VOICE,
    AssetType.IMAGE,
}
VERIFY_SUPPORTED_TYPES = {AssetType.AUDIO, AssetType.VIDEO}


@dataclass(frozen=True)
class AssetRow:
    asset_id: int
    asset_type: str
    title: str
    storage_path: str
    is_deleted: bool
    verification_status: str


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
    with get_reusable_sync_transaction() as session:
        query = session.query(AssetItemModel).order_by(AssetItemModel.id.asc())
        if not include_deleted:
            query = query.filter(AssetItemModel.deleted_at.is_(None))
        assets = query.all()

    rows: list[AssetRow] = []
    for asset in assets:
        if only_file_backed and asset.type not in FILE_BACKED_TYPES:
            continue
        rows.append(
            AssetRow(
                asset_id=asset.id,
                asset_type=asset.type.value,
                title=asset.title,
                storage_path=asset.storage_path,
                is_deleted=bool(asset.deleted_at),
                verification_status=asset.verification_status.value,
            )
        )
    return rows


def print_runtime_info() -> None:
    ffprobe_binary = fast_domain_config.assets.verification_ffprobe_binary
    ffprobe_resolved = shutil.which(ffprobe_binary)
    print("[Asset Runtime]")
    print(f"  data_path           : {fast_domain_config.data_path}")
    print(
        "  upload_root         : "
        f"{fast_domain_config.files.resolve_upload_path(fast_domain_config.data_path)}"
    )
    print(f"  ffprobe_binary      : {ffprobe_binary}")
    print(f"  ffprobe_resolved    : {ffprobe_resolved or 'NOT FOUND'}")
    print(f"  purge_retention_days: {fast_domain_config.assets.purge_retention_days}")
    print(
        "  verify_supported    : "
        + ", ".join(sorted(asset_type.value for asset_type in VERIFY_SUPPORTED_TYPES))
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
    result = _execute_verify_assets(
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
    with get_reusable_sync_transaction() as session:
        asset = session.get(AssetItemModel, asset_id)
        if asset is None:
            print(f"Asset not found: {asset_id}", file=sys.stderr)
            return 1

        service = AssetPurgeService(session=session)
        if prepare:
            asset.deleted_at = datetime.now() - timedelta(days=service.retention_days + 1)
            session.flush()

        result = service.purge_asset(asset_id)

    print("[Purge Result]")
    print(f"  asset_id    : {result.asset_id}")
    print(f"  status      : {result.status}")
    print(f"  file_deleted: {result.file_deleted}")
    return 0 if result.status in {"purged", "already_purged"} else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check asset verify/purge behavior in the current runtime environment."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("info", help="Show ffprobe and upload-path runtime information")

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

    if args.command == "info":
        print_runtime_info()
        return 0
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

    parser.error("Unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
