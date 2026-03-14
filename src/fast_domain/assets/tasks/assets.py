from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task
from repom.database import _db_manager

from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.assets.services.asset_restore_service import AssetRestoreService


def _parse_asset_ids(asset_ids: str) -> list[int]:
    if asset_ids is None or not str(asset_ids).strip():
        raise ValueError("asset_ids is required")

    parsed_ids: list[int] = []
    for raw_value in str(asset_ids).split(","):
        value = raw_value.strip()
        if not value:
            continue

        asset_id = int(value)
        if asset_id <= 0:
            raise ValueError("asset_ids must contain positive integers")
        parsed_ids.append(asset_id)

    if not parsed_ids:
        raise ValueError("asset_ids is required")

    return parsed_ids


def _execute_purge_assets(limit: int | None = None) -> dict:
    with _db_manager.get_sync_transaction() as session:
        service = AssetPurgeService(session=session)
        relation_cleanup = fast_domain_config.assets.purge_relation_cleanup
        if relation_cleanup is not None:
            service.relation_cleanup = lambda asset_id: relation_cleanup(session, asset_id)
        results = service.purge_candidates(limit=limit)

    return {
        "retention_days": service.retention_days,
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
    with _db_manager.get_sync_transaction() as session:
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


@task(track=True, api_enabled=True)
def purge_assets(c, limit: int = None):
    """Purge retained soft-deleted assets and delete owned files when present."""
    result = _execute_purge_assets(limit=limit)
    return result


@task(track=True, api_enabled=True)
def restore_assets(c, asset_ids: str):
    """Restore one or more soft-deleted assets by comma-separated ID list."""
    result = _execute_restore_assets(_parse_asset_ids(asset_ids))
    return result
