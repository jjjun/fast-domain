from fast_domain.assets.tasks.assets.common import _parse_asset_ids
from fast_domain.invoke import task
from repom.database import _db_manager


def _parse_thumbnail_sync_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"new", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: new, failed, stale, all")
    return normalized


def _execute_sync_youtube_thumbnails(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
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
            retry_after_days=retry_after_days,
            max_retries=max_retries,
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


def _execute_sync_youtube_thumbnails_balanced(
    *,
    limit: int,
    force: bool = False,
) -> dict:
    from fast_domain.assets.services.youtube_thumbnail_sync_service import (
        YoutubeThumbnailSyncService,
    )

    with _db_manager.get_sync_session() as session:
        service = YoutubeThumbnailSyncService(session=session)
        results = service.sync_thumbnails_balanced(limit=limit, force=force)

    return {
        "mode": "balanced",
        "processed_count": sum(1 for r in results if r.status == "synced"),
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


@task(track=True, api_enabled=True, arq_cron={"hour": 20, "minute": 30})
def sync_thumbnails(
    c, asset_ids: str = None, limit: int = 100, mode: str = "new", force: bool = False
):
    """Sync YouTube thumbnails by downloading images from thumbnail URLs."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_sync_youtube_thumbnails(
            asset_ids=parsed_ids,
            force=force,
        )

    return _execute_sync_youtube_thumbnails_balanced(limit=limit, force=force)


@task(track=True, arq_cron={"hour": 20, "minute": 45})
def sync_thumbnails_failed(
    c,
    limit: int = 50,
    retry_after_days: int = None,
    max_retries: int = None,
    force: bool = False,
):
    """Retry failed YouTube thumbnail syncs on a schedule."""
    return _execute_sync_youtube_thumbnails(
        mode="failed",
        limit=limit,
        retry_after_days=retry_after_days,
        max_retries=max_retries,
        force=force,
    )
