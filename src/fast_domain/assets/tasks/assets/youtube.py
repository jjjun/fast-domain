from repom.database import get_reusable_sync_session

from fast_domain.assets.tasks.assets.common import (
    _external_fetch_cron_timeout,
    _parse_asset_ids,
    _parse_maintenance_mode,
    _parse_mode,
    _parse_optional_asset_ids,
    _run_maintenance_job,
    _serialize_result_fields,
    _serialize_status_message_result,
)
from fast_domain.invoke import task

# The statuses that the thumbnail sync counters count, and the counters of a
# thumbnail sync result in result order. A status that is in none of these
# groups is in no counter.
_THUMBNAIL_SYNCED = frozenset({"synced"})
_THUMBNAIL_FAILED = frozenset({"failed"})
_THUMBNAIL_SKIPPED = frozenset({"skipped_manual", "not_found"})

_THUMBNAIL_COUNTS = {
    "synced_count": _THUMBNAIL_SYNCED,
    "failed_count": _THUMBNAIL_FAILED,
    "skipped_count": _THUMBNAIL_SKIPPED,
}
_THUMBNAIL_BALANCED_COUNTS = {
    "processed_count": _THUMBNAIL_SYNCED,
    "failed_count": _THUMBNAIL_FAILED,
    "skipped_count": _THUMBNAIL_SKIPPED,
}


def _execute_sync_youtube_thumbnails(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.youtube_thumbnail_sync_service import (
        YoutubeThumbnailSyncService,
    )

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=YoutubeThumbnailSyncService,
        call=lambda service: service.sync_thumbnails(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            source=source,
        ),
        mode=mode,
        status_groups=_THUMBNAIL_COUNTS,
        result_serializer=_serialize_status_message_result,
    )


def _execute_sync_youtube_thumbnails_balanced(
    *,
    limit: int,
    force: bool = False,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.youtube_thumbnail_sync_service import (
        YoutubeThumbnailSyncService,
    )

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=YoutubeThumbnailSyncService,
        call=lambda service: service.sync_thumbnails_balanced(
            limit=limit, force=force, source=source
        ),
        mode="balanced",
        status_groups=_THUMBNAIL_BALANCED_COUNTS,
        result_serializer=_serialize_status_message_result,
    )


def _execute_download_youtube_assets(
    *,
    mode: str = "new",
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    source: str = "cron",
) -> dict:
    from fast_domain.assets.services.youtube_download_service import (
        YoutubeDownloadService,
    )

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=YoutubeDownloadService,
        call=lambda service: service.download_assets(
            mode=mode,
            asset_ids=asset_ids,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            source=source,
        ),
        mode=mode,
        status_groups={
            "downloaded_count": {"downloaded"},
            "failed_count": {"failed"},
            "skipped_count": {
                "skipped_disabled",
                "skipped_manual",
                "skipped_not_requested",
                "skipped_processing",
                "not_found",
            },
        },
        result_serializer=_serialize_status_message_result,
    )


def _execute_delete_youtube_downloads(*, asset_ids: list[int]) -> dict:
    from fast_domain.assets.services.youtube_download_service import (
        YoutubeDownloadService,
    )

    return _run_maintenance_job(
        session_scope=get_reusable_sync_session,
        service_class=YoutubeDownloadService,
        call=lambda service: service.delete_downloads(asset_ids=asset_ids),
        mode="asset_ids",
        status_groups={
            "deleted_count": {"deleted"},
            "failed_count": {"failed", "failed_file_delete"},
            "skipped_count": {
                "skipped_manual",
                "skipped_processing",
                "skipped_queued",
                "not_found",
            },
        },
        result_serializer=lambda result: _serialize_result_fields(
            result,
            ("asset_id", "status", "message", "file_deleted"),
        ),
    )


def _parse_download_mode(mode: str) -> str:
    return _parse_mode(mode, {"new", "failed", "all"})


@task(
    track=True,
    api_enabled=True,
    arq_cron={"hour": 20, "minute": 30, "timeout": _external_fetch_cron_timeout(100)},
)
def sync_thumbnails(
    c, asset_ids: str = None, limit: int = 100, mode: str = "balanced", force: bool = False
):
    """Sync YouTube thumbnails by downloading images from thumbnail URLs."""
    parsed_ids = _parse_optional_asset_ids(asset_ids)

    if parsed_ids:
        return _execute_sync_youtube_thumbnails(
            asset_ids=parsed_ids,
            mode="all",
            force=force,
            source="api",
        )

    parsed_mode = _parse_maintenance_mode(mode, allow_balanced=True)
    if parsed_mode == "balanced":
        return _execute_sync_youtube_thumbnails_balanced(limit=limit, force=force)
    return _execute_sync_youtube_thumbnails(mode=parsed_mode, limit=limit, force=force)


@task(
    track=True,
    arq_cron={"hour": 20, "minute": 45, "timeout": _external_fetch_cron_timeout(50)},
)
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


@task(track=True, api_enabled=True, item_scoped=True)
def download(
    c,
    asset_ids: str = None,
    limit: int = 10,
    mode: str = "new",
    force: bool = False,
):
    """Download requested YouTube assets with yt-dlp."""
    parsed_ids = _parse_optional_asset_ids(asset_ids)

    if parsed_ids:
        return _execute_download_youtube_assets(
            asset_ids=parsed_ids,
            mode="all",
            force=force,
            source="api",
        )
    parsed_mode = _parse_download_mode(mode)
    return _execute_download_youtube_assets(
        mode=parsed_mode,
        limit=limit,
        force=force,
    )


@task(track=True)
def download_failed(
    c,
    limit: int = 10,
    retry_after_days: int = None,
    max_retries: int = None,
    force: bool = False,
):
    """Retry failed YouTube asset downloads."""
    return _execute_download_youtube_assets(
        mode="failed",
        limit=limit,
        retry_after_days=retry_after_days,
        max_retries=max_retries,
        force=force,
    )


@task(track=True, api_enabled=True, item_scoped=True, name="delete-downloads")
def delete_downloads(c, asset_ids: str = None):
    """Delete downloaded media files owned by selected YouTube assets."""
    if asset_ids is None or not str(asset_ids).strip():
        raise ValueError("asset_ids is required")
    return _execute_delete_youtube_downloads(asset_ids=_parse_asset_ids(asset_ids))
