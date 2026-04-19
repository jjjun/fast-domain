import sys
from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task
from repom.database import get_reusable_sync_transaction, _db_manager

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.assets.services.asset_restore_service import AssetRestoreService
from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
    serialize_verification_result,
)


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
    with _db_manager.get_sync_session() as session:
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
    with _db_manager.get_sync_session() as session:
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


def _execute_verify_assets(
    asset_ids: list[int] | None = None,
    *,
    limit: int | None = None,
    mode: str = "pending",
    source: str = "scheduled",
) -> dict:
    with get_reusable_sync_transaction() as session:
        service = AssetVerificationService(session=session)
        results = service.verify_assets(
            asset_ids=asset_ids,
            limit=limit,
            mode=mode,
            source=source,
        )

    return {
        "requested_ids": asset_ids or [],
        "mode": mode,
        "verified_count": sum(1 for result in results if result.status in {"verified", "mismatch"}),
        "failed_count": sum(1 for result in results if result.status == "verification_failed"),
        "results": [serialize_verification_result(result) for result in results],
    }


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


def _parse_verification_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"pending", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: pending, failed, stale, all")
    return normalized


@task(track=True, api_enabled=True, arq_cron={"hour": 12, "minute": 4})
def purge_assets(c, limit: int = None):
    """Purge retained soft-deleted assets and delete owned files when present."""
    result = _execute_purge_assets(limit=limit)
    return result


@task(track=True, api_enabled=True)
def restore_assets(c, asset_ids: str = None):
    """Restore soft-deleted assets by ID or select them interactively when omitted."""
    if asset_ids is None or not str(asset_ids).strip():
        if not sys.stdin or not sys.stdin.isatty():
            raise ValueError("asset_ids is required in non-interactive mode")
        selected_asset_ids = _select_deleted_asset_ids()
        if not selected_asset_ids:
            return {"requested_ids": [], "restored_count": 0, "results": []}
        result = _execute_restore_assets(selected_asset_ids)
        return result

    result = _execute_restore_assets(_parse_asset_ids(asset_ids))
    return result


@task(track=True, api_enabled=True)
def verify_assets(c, asset_ids: str = None, limit: int = None, mode: str = "pending"):
    """Verify audio and video metadata, optionally by explicit asset IDs."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    return _execute_verify_assets(
        parsed_ids,
        limit=limit,
        mode=_parse_verification_mode(mode),
        source="manual",
    )


@task(track=True, arq_cron={"hour": {0, 6, 12, 18}, "minute": 0})
def verify_failed_assets(c):
    """Retry failed asset verification records on a schedule."""
    return _execute_verify_assets(
        limit=50,
        mode="failed",
        source="arq-cron",
    )


@task(track=True, arq_cron={"hour": 3, "minute": 30})
def verify_stale_assets(c):
    """Re-check stale verified asset records on a schedule."""
    return _execute_verify_assets(
        limit=100,
        mode="stale",
        source="arq-cron",
    )


# ── YouTube Thumbnail Sync ──────────────────────────────────────────────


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
def sync_youtube_thumbnails(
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
def sync_pending_youtube_thumbnails(c):
    """Sync thumbnails for YouTube assets that haven't been synced yet."""
    return _execute_sync_youtube_thumbnails(
        mode="none",
        limit=100,
    )


@task(track=True, arq_cron={"hour": 4, "minute": 30})
def sync_failed_youtube_thumbnails(c):
    """Retry failed YouTube thumbnail syncs on a schedule."""
    return _execute_sync_youtube_thumbnails(
        mode="failed",
        limit=50,
    )


# ── Link Site Check ─────────────────────────────────────────────────────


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


@task(track=True, api_enabled=True)
def check_link_sites(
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


@task(track=True, arq_cron={"hour": 3, "minute": 0})
def check_pending_link_sites(c):
    """Check site health for link assets that have never been checked."""
    return _execute_check_link_sites(mode="unknown", limit=200)


@task(track=True, arq_cron={"hour": 3, "minute": 30})
def check_stale_link_sites(c):
    """Re-check link assets whose site health is stale."""
    return _execute_check_link_sites(mode="stale")


# ── Link Screenshot Sync ─────────────────────────────────────────────────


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
def sync_link_screenshots(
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
def sync_pending_link_screenshots(c):
    """Sync screenshots for link assets that have not been captured yet."""
    return _execute_sync_link_screenshots(mode="none", limit=50)


@task(track=True, arq_cron={"hour": 5, "minute": 30})
def sync_failed_link_screenshots(c):
    """Retry failed link asset screenshot syncs on a schedule."""
    return _execute_sync_link_screenshots(mode="failed", limit=30)
