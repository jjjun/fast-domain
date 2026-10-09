from repom.database import get_reusable_sync_session

from fast_domain.assets.tasks.assets.common import (
    _build_task_result,
    _external_fetch_cron_timeout,
    _parse_asset_ids,
    _parse_maintenance_mode,
    _serialize_result_fields,
)
from fast_domain.invoke import task


def _serialize_site_check_result(result) -> dict:
    return _serialize_result_fields(
        result,
        ("asset_id", "status", "http_status", "message"),
    )


def _serialize_status_message_result(result) -> dict:
    return _serialize_result_fields(result, ("asset_id", "status", "message"))


def _execute_check_link_sites(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    with get_reusable_sync_session() as session:
        service = LinkSiteCheckService(session=session)
        results = service.check_sites(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            source=source,
        )

    return _build_task_result(
        mode=mode,
        results=results,
        status_groups={
            "ok_count": {"ok"},
            "redirect_count": {"redirect"},
            "error_count": {"error", "timeout"},
            "skipped_count": {"not_found"},
        },
        result_serializer=_serialize_site_check_result,
    )


def _execute_check_link_sites_balanced(
    *,
    limit: int,
    force: bool = False,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    with get_reusable_sync_session() as session:
        service = LinkSiteCheckService(session=session)
        results = service.check_sites_balanced(limit=limit, force=force, source=source)

    return _build_task_result(
        mode="balanced",
        results=results,
        status_groups={
            "processed_count": {"ok", "redirect"},
            "failed_count": {"error", "timeout"},
            "skipped_count": {"not_found"},
            "ok_count": {"ok"},
            "redirect_count": {"redirect"},
        },
        result_serializer=_serialize_site_check_result,
    )


@task(
    track=True,
    api_enabled=True,
    arq_cron={"hour": 19, "minute": 30, "timeout": _external_fetch_cron_timeout(50)},
)
def check_sites(
    c, asset_ids: str = None, limit: int = 50, mode: str = "balanced", force: bool = False
):
    """Check whether link asset URLs are reachable."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_check_link_sites(
            asset_ids=parsed_ids, mode="all", force=force, source="api"
        )

    parsed_mode = _parse_maintenance_mode(mode, allow_balanced=True)
    if parsed_mode == "balanced":
        return _execute_check_link_sites_balanced(limit=limit, force=force)
    return _execute_check_link_sites(mode=parsed_mode, limit=limit, force=force)


def _execute_sync_link_screenshots(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.link_screenshot_sync_service import (
        LinkScreenshotSyncService,
    )

    with get_reusable_sync_session() as session:
        service = LinkScreenshotSyncService(session=session)
        results = service.sync_screenshots(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            source=source,
        )

    return _build_task_result(
        mode=mode,
        results=results,
        status_groups={
            "synced_count": {"synced"},
            "failed_count": {"failed"},
            "skipped_count": {"skipped_manual", "skipped_disabled", "not_found"},
        },
        result_serializer=_serialize_status_message_result,
    )


def _execute_sync_link_screenshots_balanced(
    *,
    limit: int,
    force: bool = False,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.link_screenshot_sync_service import (
        LinkScreenshotSyncService,
    )

    with get_reusable_sync_session() as session:
        service = LinkScreenshotSyncService(session=session)
        results = service.sync_screenshots_balanced(limit=limit, force=force, source=source)

    return _build_task_result(
        mode="balanced",
        results=results,
        status_groups={
            "processed_count": {"synced"},
            "failed_count": {"failed"},
            "skipped_count": {"skipped_manual", "skipped_disabled", "not_found"},
        },
        result_serializer=_serialize_status_message_result,
    )


@task(
    track=True,
    api_enabled=True,
    arq_cron={"hour": 20, "minute": 0, "timeout": _external_fetch_cron_timeout(50)},
)
def sync_screenshots(
    c, asset_ids: str = None, limit: int = 50, mode: str = "balanced", force: bool = False
):
    """Sync page screenshots for link assets."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None

    if parsed_ids:
        return _execute_sync_link_screenshots(
            asset_ids=parsed_ids, mode="all", force=force, source="api"
        )

    parsed_mode = _parse_maintenance_mode(mode, allow_balanced=True)
    if parsed_mode == "balanced":
        return _execute_sync_link_screenshots_balanced(limit=limit, force=force)
    return _execute_sync_link_screenshots(mode=parsed_mode, limit=limit, force=force)


@task(
    track=True,
    arq_cron={"hour": 19, "minute": 45, "timeout": _external_fetch_cron_timeout(30)},
)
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


@task(
    track=True,
    arq_cron={"hour": 20, "minute": 15, "timeout": _external_fetch_cron_timeout(30)},
)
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
