"""Serialization helpers for assets responses."""

from __future__ import annotations

from typing import Any, Dict, Iterable

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetLicenseStatus,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel


def build_asset_content_url(asset: AssetItemModel) -> str | None:
    if asset.deleted_at is not None:
        return None
    if not asset.storage_path:
        return None
    if asset.type not in {AssetType.AUDIO, AssetType.VIDEO, AssetType.IMAGE}:
        return None
    return f"/media/assets/{asset.id}"


def serialize_asset_tag(tag: AssetItemTagModel) -> Dict[str, Any]:
    return {
        "id": tag.id,
        "name": tag.name,
    }


def _safe_verification_error(error: str | None) -> str:
    if not error:
        return ""
    return error if error.isidentifier() else "VerificationError"


def serialize_asset_item(asset: AssetItemModel) -> Dict[str, Any]:
    verification_status = asset.verification_status or AssetVerificationStatus.NOT_REQUIRED
    license_status = asset.license_status or AssetLicenseStatus.UNKNOWN
    data = {
        "id": asset.id,
        "title": asset.title,
        "type": asset.type.value,
        "identity_type": asset.identity_type,
        "identity_key": asset.identity_key,
        "note": asset.note,
        "meta": asset.meta if asset.meta else {},
        "content_url": build_asset_content_url(asset),
        "size_bytes": asset.size_bytes,
        "created_at": asset.created_at.isoformat() if asset.created_at else None,
        "updated_at": asset.updated_at.isoformat() if asset.updated_at else None,
        "deleted_at": asset.deleted_at.isoformat() if asset.deleted_at else None,
        "verification_status": verification_status.value,
        "verified_at": asset.verified_at.isoformat() if asset.verified_at else None,
        "verification_error": _safe_verification_error(asset.verification_error),
        "visibility": asset.visibility.value,
        "source": asset.source or "",
        "license_status": license_status.value,
        "license_url": asset.license_url or "",
        "license_note": asset.license_note or "",
        "attribution": asset.attribution or "",
    }

    if asset.type == AssetType.AUDIO and asset.audio:
        data["duration_ms"] = asset.audio.duration_ms
        data["type_id"] = asset.audio.id
    elif asset.type == AssetType.VIDEO and asset.video:
        data["width"] = asset.video.width
        data["height"] = asset.video.height
        data["fps"] = asset.video.fps
        data["duration_ms"] = asset.video.duration_ms
        data["codec"] = asset.video.codec
        data["type_id"] = asset.video.id
    elif asset.type == AssetType.IMAGE and asset.image:
        data["width"] = asset.image.width
        data["height"] = asset.image.height
        data["type_id"] = asset.image.id
    elif asset.type == AssetType.YOUTUBE and asset.youtube:
        data["video_id"] = asset.youtube.video_id
        data["youtube_url"] = asset.youtube.youtube_url
        data["channel_name"] = asset.youtube.channel_name
        data["duration_ms"] = asset.youtube.duration_ms
        data["thumbnail_url"] = asset.youtube.thumbnail_url
        data["thumbnail_content_url"] = (
            f"/media/assets/{asset.id}/thumbnail"
            if asset.deleted_at is None and asset.youtube.thumbnail_storage_path
            else None
        )
        data["thumbnail_sync_status"] = asset.youtube.thumbnail_sync_status
        data["download_requested"] = asset.youtube.download_requested
        data["download_mode"] = asset.youtube.download_mode
        data["download_status"] = asset.youtube.download_status
        data["download_task_log_id"] = asset.youtube.download_task_log_id
        data["download_arq_job_id"] = asset.youtube.download_arq_job_id
        data["download_content_url"] = (
            f"/media/assets/{asset.id}/download"
            if asset.deleted_at is None and asset.youtube.download_storage_path
            else None
        )
        data["download_audio_content_url"] = (
            f"/media/assets/{asset.id}/download/audio"
            if asset.deleted_at is None and asset.youtube.download_audio_storage_path
            else None
        )
        data["download_video_content_url"] = (
            f"/media/assets/{asset.id}/download/video"
            if asset.deleted_at is None and asset.youtube.download_video_storage_path
            else None
        )
        data["download_requested_at"] = (
            asset.youtube.download_requested_at.isoformat()
            if asset.youtube.download_requested_at
            else None
        )
        data["download_started_at"] = (
            asset.youtube.download_started_at.isoformat()
            if asset.youtube.download_started_at
            else None
        )
        data["download_finished_at"] = (
            asset.youtube.download_finished_at.isoformat()
            if asset.youtube.download_finished_at
            else None
        )
        data["download_error"] = asset.youtube.download_error or ""
        data["download_progress_percent"] = asset.youtube.download_progress_percent
        data["download_progress_stage"] = asset.youtube.download_progress_stage
        data["download_progress_updated_at"] = (
            asset.youtube.download_progress_updated_at.isoformat()
            if asset.youtube.download_progress_updated_at
            else None
        )
        data["type_id"] = asset.youtube.id
    elif asset.type == AssetType.LINK and asset.link:
        data["url"] = asset.link.url
        data["link_type"] = asset.link.link_type
        data["site_name"] = asset.link.site_name
        data["description"] = asset.link.description
        data["site_check_status"] = asset.link.site_check_status
        data["site_checked_at"] = (
            asset.link.site_checked_at.isoformat() if asset.link.site_checked_at else None
        )
        data["site_check_http_status"] = asset.link.site_check_http_status
        data["screenshot_content_url"] = (
            f"/media/assets/{asset.id}/screenshot"
            if asset.deleted_at is None and asset.link.screenshot_storage_path
            else None
        )
        data["screenshot_sync_status"] = asset.link.screenshot_sync_status
        data["type_id"] = asset.link.id

    data["tags"] = [serialize_asset_tag(tag) for tag in asset.tags or []]

    return data


def serialize_asset_items(items: Iterable[AssetItemModel]) -> list[Dict[str, Any]]:
    return [serialize_asset_item(item) for item in items]
