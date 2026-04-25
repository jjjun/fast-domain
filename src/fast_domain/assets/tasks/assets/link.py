from fast_domain.assets.tasks.assets.common import _parse_asset_ids
from fast_domain.invoke import task
from repom.database import _db_manager


def _parse_site_check_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"new", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: new, failed, stale, all")
    return normalized


def _execute_check_link_sites(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
) -> dict:
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    with _db_manager.get_sync_session() as session:
        service = LinkSiteCheckService(session=session)
        results = service.check_sites(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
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


def _execute_check_link_sites_balanced(
    *,
    limit: int,
    force: bool = False,
) -> dict:
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    with _db_manager.get_sync_session() as session:
        service = LinkSiteCheckService(session=session)
        results = service.check_sites_balanced(limit=limit, force=force)

    return {
        "mode": "balanced",
        "processed_count": sum(1 for r in results if r.status in {"ok", "redirect"}),
        "failed_count": sum(1 for r in results if r.status in {"error", "timeout"}),
        "skipped_count": sum(1 for r in results if r.status == "not_found"),
        "ok_count": sum(1 for r in results if r.status == "ok"),
        "redirect_count": sum(1 for r in results if r.status == "redirect"),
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


@task(track=True, api_enabled=True, arq_cron={"hour": 19, "minute": 30})
def check_sites(
    c, asset_ids: str = None, limit: int = 50, mode: str = "new", force: bool = False
):
    """Check whether link asset URLs are reachable."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_check_link_sites(asset_ids=parsed_ids, force=force)

    return _execute_check_link_sites_balanced(limit=limit, force=force)


def _parse_screenshot_sync_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"new", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: new, failed, stale, all")
    return normalized


def _execute_sync_link_screenshots(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
) -> dict:
    from fast_domain.assets.services.link_screenshot_sync_service import LinkScreenshotSyncService

    with _db_manager.get_sync_session() as session:
        service = LinkScreenshotSyncService(session=session)
        results = service.sync_screenshots(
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


def _execute_sync_link_screenshots_balanced(
    *,
    limit: int,
    force: bool = False,
) -> dict:
    from fast_domain.assets.services.link_screenshot_sync_service import LinkScreenshotSyncService

    with _db_manager.get_sync_session() as session:
        service = LinkScreenshotSyncService(session=session)
        results = service.sync_screenshots_balanced(limit=limit, force=force)

    return {
        "mode": "balanced",
        "processed_count": sum(1 for r in results if r.status == "synced"),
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


@task(track=True, api_enabled=True, arq_cron={"hour": 20, "minute": 0})
def sync_screenshots(
    c, asset_ids: str = None, limit: int = 50, mode: str = "new", force: bool = False
):
    """Sync page screenshots for link assets."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_sync_link_screenshots(asset_ids=parsed_ids, force=force)

    return _execute_sync_link_screenshots_balanced(limit=limit, force=force)


@task(track=True, arq_cron={"hour": 19, "minute": 45})
def check_sites_failed(
    c,
    limit: int = 30,
    retry_after_days: int = None,
    max_retries: int = None,
    force: bool = False,
):
    """Retry failed link site checks on a schedule."""
    return _execute_check_link_sites(
        mode="failed",
        limit=limit,
        retry_after_days=retry_after_days,
        max_retries=max_retries,
        force=force,
    )


@task(track=True, arq_cron={"hour": 20, "minute": 15})
def sync_screenshots_failed(
    c,
    limit: int = 30,
    retry_after_days: int = None,
    max_retries: int = None,
    force: bool = False,
):
    """Retry failed link asset screenshot syncs on a schedule."""
    return _execute_sync_link_screenshots(
        mode="failed",
        limit=limit,
        retry_after_days=retry_after_days,
        max_retries=max_retries,
        force=force,
    )
