"""Async orchestrator for the YouTube asset download request lifecycle.

This is the supported entry point for callers outside the assets API router
(for example a project-side wrapper around a YouTube asset). It owns commit
ordering, the arq enqueue, the write-back of task/job ids, the queued-job
abort path, and the enqueue-failure marking. It must not import fastapi;
callers map the raised exceptions to HTTP responses.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadStatus,
)
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.schemas.asset_item import (
    AssetItemYoutubeDownloadRequest,
    AssetItemYoutubeDownloadUpdate,
)
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.asset_job_log_service import record_asset_job_outcome
from fast_domain.assets.services.youtube_download_cleanup import (
    delete_youtube_download_files,
    reset_youtube_download_state,
)
from fast_domain.assets.services.youtube_download_errors import sanitize_download_error
from fast_domain.assets.services.youtube_download_request import (
    apply_youtube_download_request,
    clear_youtube_download_queue_state,
    ensure_youtube_download_cancellable,
    ensure_youtube_download_deletable,
    ensure_youtube_download_requestable,
    mark_youtube_download_failed,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import (
    ConflictError,
    ResourceNotFoundError,
    ServiceUnavailableError,
)
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.service import (
    TaskNotApiEnabledError,
    TaskNotFoundError,
    enqueue_invoke_task_allowing_duplicate_task_log,
)

_YOUTUBE_ASSET_NOT_FOUND_DETAIL = "YouTube asset not found"
# arq only confirms an abort once a worker polls the abort marker and reports the
# job as cancelled; that can take longer than one poll cycle to actually land. A 1s
# budget here raised spurious 503s on real Redis (observed 1.31s and 3.01s aborts
# against arq's own 0.5s default poll_delay), for an abort that had in fact
# succeeded. 10s keeps more than 3x margin over that, including for a worker
# configured with a slower poll_delay (see FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS in
# fast_domain.arq.worker_builder). See fast-domain#329.
_ABORT_ARQ_JOB_TIMEOUT_SECONDS = 10.0


@dataclass
class YoutubeDownloadRequestResult:
    """Result of enqueueing a YouTube asset download."""

    asset: AssetItemModel
    task_log_id: int
    arq_job_id: str | None
    status: str


@dataclass
class YoutubeDownloadSettingsUpdateResult:
    """Result of updating YouTube download settings."""

    asset: AssetItemModel


@dataclass
class YoutubeDownloadRemovalResult:
    """Result of deleting downloaded media owned by a YouTube asset."""

    asset: AssetItemModel
    file_deleted: bool


async def request_download(
    session: AsyncSession,
    item_id: int,
    payload: AssetItemYoutubeDownloadRequest,
) -> YoutubeDownloadRequestResult:
    """Mark a YouTube asset as queued and enqueue its download task."""
    if not fast_domain_config.assets.youtube_download_enabled:
        raise ConflictError("YouTube download is disabled")
    if not getattr(fast_domain_config.arq, "enable", False):
        raise ServiceUnavailableError("ARQ is not enabled")
    asset, youtube = await _get_youtube_asset(session, item_id)
    ensure_youtube_download_requestable(youtube)
    apply_youtube_download_request(youtube, download_mode=payload.download_mode)
    await session.commit()
    try:
        enqueue_result = await enqueue_invoke_task_allowing_duplicate_task_log(
            "assets.youtube.download", asset_ids=str(item_id), force=False
        )
    except (
        TaskNotFoundError,
        TaskNotApiEnabledError,
        TaskRegistryNotReadyError,
    ) as exc:
        await _mark_youtube_download_enqueue_failed(session, item_id, exc)
        raise ServiceUnavailableError(sanitize_download_error(str(exc))) from exc
    except Exception as exc:
        await _mark_youtube_download_enqueue_failed(session, item_id, exc)
        raise ServiceUnavailableError(
            sanitize_download_error(f"Failed to enqueue YouTube download: {exc}")
        ) from exc
    await session.refresh(asset.youtube)
    asset.youtube.download_task_log_id = int(enqueue_result["task_log_id"])
    asset.youtube.download_arq_job_id = enqueue_result.get("arq_job_id") or None
    if asset.youtube.download_status == YoutubeDownloadStatus.NONE:
        asset.youtube.download_status = YoutubeDownloadStatus.QUEUED
    await session.commit()
    asset = await _reload_asset(session, item_id)
    return YoutubeDownloadRequestResult(
        asset=asset,
        task_log_id=enqueue_result["task_log_id"],
        arq_job_id=enqueue_result.get("arq_job_id") or None,
        status=enqueue_result["status"],
    )


async def update_download_settings(
    session: AsyncSession,
    item_id: int,
    payload: AssetItemYoutubeDownloadUpdate,
) -> YoutubeDownloadSettingsUpdateResult:
    """Update download settings for a YouTube asset."""
    _, youtube = await _get_youtube_asset(session, item_id)
    if payload.download_requested is not None:
        if payload.download_requested is False:
            await _cancel_youtube_download_request_if_queued(session, youtube)
        youtube.download_requested = payload.download_requested
    if payload.download_mode is not None:
        youtube.download_mode = payload.download_mode
    await session.commit()
    asset = await _reload_asset(session, item_id)
    return YoutubeDownloadSettingsUpdateResult(asset=asset)


async def delete_download(
    session: AsyncSession,
    item_id: int,
) -> YoutubeDownloadRemovalResult:
    """Delete downloaded media files owned by a YouTube asset."""
    _, youtube = await _get_youtube_asset(session, item_id)
    ensure_youtube_download_deletable(youtube)
    file_deleted = await asyncio.to_thread(delete_youtube_download_files, youtube)
    reset_youtube_download_state(youtube)
    await session.commit()
    asset = await _reload_asset(session, item_id)
    return YoutubeDownloadRemovalResult(asset=asset, file_deleted=file_deleted)


async def _get_youtube_asset(
    session: AsyncSession,
    item_id: int,
) -> tuple[AssetItemModel, AssetItemYoutubeModel]:
    asset = await AssetItemService(session=session).get_asset_by_id(
        item_id,
        options=AssetItemRepository.type_detail_load_options(AssetType.YOUTUBE),
    )
    if asset is None or asset.type != AssetType.YOUTUBE or asset.youtube is None:
        raise ResourceNotFoundError(_YOUTUBE_ASSET_NOT_FOUND_DETAIL)
    return asset, asset.youtube


async def _reload_asset(session: AsyncSession, item_id: int) -> AssetItemModel:
    return await AssetItemService(session=session).get_asset_by_id(
        item_id, options=AssetItemRepository.detail_load_options()
    )


async def _mark_youtube_download_enqueue_failed(
    session: AsyncSession, item_id: int, exc: Exception
) -> None:
    try:
        _, youtube = await _get_youtube_asset(session, item_id)
    except ResourceNotFoundError:
        return
    mark_youtube_download_failed(
        youtube,
        sanitize_download_error(f"Failed to enqueue YouTube download: {exc}"),
        count_retry=False,
    )
    await session.commit()


async def _cancel_youtube_download_request_if_queued(
    session: AsyncSession,
    youtube: AssetItemYoutubeModel,
) -> None:
    ensure_youtube_download_cancellable(youtube)
    if youtube.download_status != YoutubeDownloadStatus.QUEUED:
        return
    if youtube.download_arq_job_id:
        try:
            aborted = await _abort_arq_job(youtube.download_arq_job_id)
        except Exception as exc:
            raise ServiceUnavailableError(
                sanitize_download_error(f"Failed to cancel queued YouTube download job: {exc}")
            ) from exc
        if not aborted:
            raise ConflictError("Queued YouTube download job could not be cancelled")
    task_log_id = youtube.download_task_log_id
    download_mode = youtube.download_mode
    clear_youtube_download_queue_state(youtube)
    record_asset_job_outcome(
        session,
        asset_item_id=youtube.asset_item_id,
        kind="youtube_download",
        status="cancelled",
        source="api",
        detail={"download_mode": download_mode.value if download_mode else None},
        task_log_id=task_log_id,
        finished_at=datetime.now(timezone.utc),
    )


async def _abort_arq_job(arq_job_id: str) -> bool:
    from arq.jobs import Job

    from fast_domain.arq.dependencies import get_redis_pool

    return await Job(arq_job_id, await get_redis_pool()).abort(
        timeout=_ABORT_ARQ_JOB_TIMEOUT_SECONDS
    )
