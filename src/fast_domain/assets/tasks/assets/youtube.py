from fast_domain.assets.tasks.assets.common import _parse_asset_ids
from fast_domain.invoke import task
from repom.database import _db_manager


def _parse_thumbnail_sync_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"none", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: none, failed, stale, all")
    return normalized


def _execute_sync_youtube_thumbnails(
    *,
    mode: str = "none",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict:
    from fast_domain.assets.services.youtube_thumbnail_sync_service import (
        YoutubeThumbnailSyncService,
    )

    with _db_manager.get_sync_session() as session:
        service = YoutubeThumbnailSyncService(session=session)
        results = service.sync_thumbnails(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
        )

    return {
        "mode": mode,
        "synced_count": sum(1 for r in results if r.status == "synced"),
        "failed_count": sum(1 for r in results if r.status == "failed"),
        "skipped_count": sum(
            1 for r in results if r.status in {"skipped_manual", "not_found"}
        ),
        "results": [
            {
                "asset_id": r.asset_id,
                "status": r.status,
                "message": r.message,
            }
            for r in results
        ],
    }


@task(track=True, api_enabled=True)
def sync_thumbnails(
    c, asset_ids: str = None, limit: int = None, mode: str = "none", force: bool = False
):
    """Sync YouTube thumbnails by downloading images from thumbnail URLs."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_sync_youtube_thumbnails(
            asset_ids=parsed_ids,
            force=force,
        )

    return _execute_sync_youtube_thumbnails(
        mode=_parse_thumbnail_sync_mode(mode),
        limit=limit,
        force=force,
    )


@task(track=True, arq_cron={"hour": 4, "minute": 0})
def sync_pending_thumbnails(c):
    """Sync thumbnails for YouTube assets that haven't been synced yet."""
    return _execute_sync_youtube_thumbnails(
        mode="none",
        limit=100,
    )


@task(track=True, arq_cron={"hour": 4, "minute": 30})
def sync_failed_thumbnails(c):
    """Retry failed YouTube thumbnail syncs on a schedule."""
    return _execute_sync_youtube_thumbnails(
        mode="failed",
        limit=50,
    )
