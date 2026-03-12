from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task
from repom.database import _db_manager

from fast_domain.assets.services.asset_purge_service import AssetPurgeService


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


@task(track=True, api_enabled=True)
def purge_assets(c, limit: int = None):
    """Purge retained soft-deleted assets and delete owned files when present."""
    result = _execute_purge_assets(limit=limit)
    return result
