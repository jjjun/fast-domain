import json
import sys

from repom.database import get_reusable_sync_session, get_reusable_sync_transaction

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.assets.services.asset_restore_service import AssetRestoreService
from fast_domain.assets.tasks.assets.common import _parse_asset_ids
from fast_domain.config import config as fast_domain_config


def _execute_purge_assets(
    limit: int | None = None,
    *,
    asset_ids: list[int] | None = None,
    retention_days: int | None = None,
) -> dict:
    with get_reusable_sync_session() as session:
        service = AssetPurgeService(session=session, retention_days=retention_days)
        relation_cleanup = fast_domain_config.assets.purge_relation_cleanup
        if relation_cleanup is not None:
            service.relation_cleanup = lambda asset_id: relation_cleanup(session, asset_id)
        if asset_ids:
            results = [service.purge_asset(asset_id) for asset_id in asset_ids]
        else:
            results = service.purge_candidates(limit=limit)

    return {
        "retention_days": service.retention_days,
        "requested_ids": asset_ids or [],
        "purged_count": sum(1 for result in results if result.status == "purged"),
        "results": [
            {
                "asset_id": result.asset_id,
                "status": result.status,
                "file_deleted": result.file_deleted,
            }
            for result in results
        ],
    }


def _execute_restore_assets(asset_ids: list[int]) -> dict:
    with get_reusable_sync_session() as session:
        service = AssetRestoreService(session=session)
        results = [service.restore_asset(asset_id) for asset_id in asset_ids]

    return {
        "requested_ids": asset_ids,
        "restored_count": sum(1 for result in results if result.status == "restored"),
        "results": [
            {
                "asset_id": result.asset_id,
                "status": result.status,
            }
            for result in results
        ],
    }


def _parse_optional_non_negative_int(value, *, name: str) -> int | None:
    if value is None or not str(value).strip():
        return None

    parsed_value = int(value)
    if parsed_value < 0:
        raise ValueError(f"{name} must be zero or positive")
    return parsed_value


def _list_deleted_assets() -> list[dict]:
    with get_reusable_sync_transaction() as session:
        repo = SyncAssetItemRepository(AssetItemModel, session=session)
        deleted_assets = repo.find_deleted(order_by="deleted_at:desc")
        return [
            {
                "id": asset.id,
                "title": asset.title,
                "type": asset.type.value,
                "deleted_at": asset.deleted_at.isoformat() if asset.deleted_at else "",
            }
            for asset in deleted_assets
        ]


def _select_deleted_asset_ids() -> list[int]:
    deleted_assets = _list_deleted_assets()
    if not deleted_assets:
        print("No soft-deleted assets found.")
        return []

    print("Soft-deleted assets:")
    for index, asset in enumerate(deleted_assets, start=1):
        print(
            f"{index}. id={asset['id']} type={asset['type']} "
            f"title={asset['title']} deleted_at={asset['deleted_at']}"
        )

    while True:
        raw_value = input(
            "Select asset numbers to restore (comma-separated, blank to cancel): "
        ).strip()
        if not raw_value:
            print("Restore cancelled.")
            return []

        try:
            selections = []
            for chunk in raw_value.split(","):
                value = chunk.strip()
                if not value:
                    continue
                selection = int(value)
                if selection <= 0 or selection > len(deleted_assets):
                    raise ValueError
                selections.append(selection)
        except ValueError:
            print("Invalid selection. Enter list numbers like 1 or 1,3.")
            continue

        selected_ids: list[int] = []
        for selection in selections:
            asset_id = deleted_assets[selection - 1]["id"]
            if asset_id not in selected_ids:
                selected_ids.append(asset_id)
        return selected_ids


def purge(c, limit: int = None, asset_ids: str = None, retention_days: int = None):
    """Purge retained soft-deleted assets and delete owned files when present."""
    parsed_asset_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    parsed_limit = _parse_optional_non_negative_int(limit, name="limit")
    parsed_retention_days = _parse_optional_non_negative_int(
        retention_days,
        name="retention_days",
    )
    result = _execute_purge_assets(
        limit=parsed_limit,
        asset_ids=parsed_asset_ids,
        retention_days=parsed_retention_days,
    )
    print(json.dumps(result, ensure_ascii=False))
    return result


def restore(c, asset_ids: str = None):
    """Restore soft-deleted assets by ID or select them interactively when omitted."""
    if asset_ids is None or not str(asset_ids).strip():
        if not sys.stdin or not sys.stdin.isatty():
            raise ValueError("asset_ids is required in non-interactive mode")
        selected_asset_ids = _select_deleted_asset_ids()
        if not selected_asset_ids:
            return {"requested_ids": [], "restored_count": 0, "results": []}
        return _execute_restore_assets(selected_asset_ids)

    return _execute_restore_assets(_parse_asset_ids(asset_ids))
