from fast_domain.assets.tasks.assets.common import _parse_asset_ids
from fast_domain.invoke import task
from repom.database import _db_manager


def _parse_site_check_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"unknown", "error", "stale", "all"}:
        raise ValueError("mode must be one of: unknown, error, stale, all")
    return normalized


def _execute_check_link_sites(
    *,
    mode: str = "unknown",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict:
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    with _db_manager.get_sync_session() as session:
        service = LinkSiteCheckService(session=session)
        results = service.check_sites(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
        )

    return {
        "mode": mode,
        "ok_count": sum(1 for r in results if r.status == "ok"),
        "redirect_count": sum(1 for r in results if r.status == "redirect"),
        "error_count": sum(1 for r in results if r.status in {"error", "timeout"}),
        "skipped_count": sum(1 for r in results if r.status == "not_found"),
        "results": [
            {
                "asset_id": r.asset_id,
                "status": r.status,
                "http_status": r.http_status,
                "message": r.message,
            }
            for r in results
        ],
    }


@task(track=True, api_enabled=True, arq_cron={"hour": 3, "minute": 0})
def check_sites(
    c, asset_ids: str = None, limit: int = None, mode: str = "unknown", force: bool = False
):
    """Check whether link asset URLs are reachable."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_check_link_sites(asset_ids=parsed_ids, force=force)

    return _execute_check_link_sites(
        mode=_parse_site_check_mode(mode),
        limit=limit,
        force=force,
    )


@task(track=True, arq_cron={"hour": 3, "minute": 30})
def check_stale_sites(c):
    """Re-check link assets whose site health is stale."""
    return _execute_check_link_sites(mode="stale")


def _parse_screenshot_sync_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"none", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: none, failed, stale, all")
    return normalized


def _execute_sync_link_screenshots(
    *,
    mode: str = "none",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict:
    from fast_domain.assets.services.link_screenshot_sync_service import LinkScreenshotSyncService

    with _db_manager.get_sync_session() as session:
        service = LinkScreenshotSyncService(session=session)
        results = service.sync_screenshots(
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
            1 for r in results if r.status in {"skipped_manual", "skipped_disabled", "not_found"}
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
def sync_screenshots(
    c, asset_ids: str = None, limit: int = None, mode: str = "none", force: bool = False
):
    """Sync page screenshots for link assets."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_sync_link_screenshots(asset_ids=parsed_ids, force=force)

    return _execute_sync_link_screenshots(
        mode=_parse_screenshot_sync_mode(mode),
        limit=limit,
        force=force,
    )


@task(track=True, arq_cron={"hour": 5, "minute": 0})
def sync_pending_screenshots(c):
    """Sync screenshots for link assets that have not been captured yet."""
    return _execute_sync_link_screenshots(mode="none", limit=50)


@task(track=True, arq_cron={"hour": 5, "minute": 30})
def sync_failed_screenshots(c):
    """Retry failed link asset screenshot syncs on a schedule."""
    return _execute_sync_link_screenshots(mode="failed", limit=30)
