from repom.database import get_reusable_sync_session

from fast_domain.assets.tasks.assets.common import (
    _external_fetch_cron_timeout,
    _parse_maintenance_mode,
    _parse_optional_asset_ids,
    _run_maintenance_job,
    _serialize_result_fields,
    _serialize_status_message_result,
)
from fast_domain.invoke import task

# The statuses that the site check counters count. A status that is in none of
# these groups is in no counter.
_SITE_CHECK_OK = frozenset({"ok"})
_SITE_CHECK_REDIRECT = frozenset({"redirect"})
_SITE_CHECK_FAILED = frozenset({"error", "timeout"})
_SITE_CHECK_SKIPPED = frozenset({"not_found"})

# The counters of a site check result, in result order.
_SITE_CHECK_COUNTS = {
    "ok_count": _SITE_CHECK_OK,
    "redirect_count": _SITE_CHECK_REDIRECT,
    "error_count": _SITE_CHECK_FAILED,
    "skipped_count": _SITE_CHECK_SKIPPED,
}
_SITE_CHECK_BALANCED_COUNTS = {
    "processed_count": _SITE_CHECK_OK | _SITE_CHECK_REDIRECT,
    "failed_count": _SITE_CHECK_FAILED,
    "skipped_count": _SITE_CHECK_SKIPPED,
    "ok_count": _SITE_CHECK_OK,
    "redirect_count": _SITE_CHECK_REDIRECT,
}


def _serialize_site_check_result(result) -> dict:
    return _serialize_result_fields(
        result,
        ("asset_id", "status", "http_status", "message"),
    )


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

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=LinkSiteCheckService,
        call=lambda service: service.check_sites(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            source=source,
        ),
        mode=mode,
        status_groups=_SITE_CHECK_COUNTS,
        result_serializer=_serialize_site_check_result,
    )


def _execute_check_link_sites_balanced(
    *,
    limit: int,
    force: bool = False,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=LinkSiteCheckService,
        call=lambda service: service.check_sites_balanced(
            limit=limit, force=force, source=source
        ),
        mode="balanced",
        status_groups=_SITE_CHECK_BALANCED_COUNTS,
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
    parsed_ids = _parse_optional_asset_ids(asset_ids)

    if parsed_ids:
        return _execute_check_link_sites(
            asset_ids=parsed_ids, mode="all", force=force, source="api"
        )

    parsed_mode = _parse_maintenance_mode(mode, allow_balanced=True)
    if parsed_mode == "balanced":
        return _execute_check_link_sites_balanced(limit=limit, force=force)
    return _execute_check_link_sites(mode=parsed_mode, limit=limit, force=force)


# The statuses that the screenshot sync counters count, and the counters of a
# screenshot sync result in result order.
_SCREENSHOT_SYNCED = frozenset({"synced"})
_SCREENSHOT_FAILED = frozenset({"failed"})
_SCREENSHOT_SKIPPED = frozenset({"skipped_manual", "skipped_disabled", "not_found"})

_SCREENSHOT_COUNTS = {
    "synced_count": _SCREENSHOT_SYNCED,
    "failed_count": _SCREENSHOT_FAILED,
    "skipped_count": _SCREENSHOT_SKIPPED,
}
_SCREENSHOT_BALANCED_COUNTS = {
    "processed_count": _SCREENSHOT_SYNCED,
    "failed_count": _SCREENSHOT_FAILED,
    "skipped_count": _SCREENSHOT_SKIPPED,
}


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

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=LinkScreenshotSyncService,
        call=lambda service: service.sync_screenshots(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            source=source,
        ),
        mode=mode,
        status_groups=_SCREENSHOT_COUNTS,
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

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=LinkScreenshotSyncService,
        call=lambda service: service.sync_screenshots_balanced(
            limit=limit, force=force, source=source
        ),
        mode="balanced",
        status_groups=_SCREENSHOT_BALANCED_COUNTS,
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
    parsed_ids = _parse_optional_asset_ids(asset_ids)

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
