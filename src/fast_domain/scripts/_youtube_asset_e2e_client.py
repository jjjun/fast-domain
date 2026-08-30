"""YouTube-specific HTTP primitives for the YouTube asset download E2E script."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import httpx

from fast_domain.scripts._asset_e2e_client import CheckFailure
from fast_domain.scripts._asset_e2e_client import item as _item
from fast_domain.scripts._asset_e2e_client import json_object as _json
from fast_domain.scripts._asset_e2e_client import require_status as _require_status

if TYPE_CHECKING:
    from fast_domain.scripts.youtube_asset_download_e2e import CheckConfig

DOWNLOAD_DELETE_RETRY_ATTEMPTS = 10
DOWNLOAD_DELETE_RETRY_DELAY_SECONDS = 0.5


def create_youtube_asset(client: httpx.Client, config: CheckConfig) -> int:
    title = f"{config.title_prefix} {int(time.time())}"
    response = client.post(
        "/assets/youtubes",
        json={
            "title": title,
            "youtube_url": config.youtube_url,
            "visibility": "admin",
            "download_requested": True,
            "download_mode": config.modes[0],
            "meta": {
                "created_by": "fast_domain.scripts.youtube_asset_download_e2e",
            },
        },
    )
    _require_status(response, 200, label="create YouTube asset")
    item = _item(_json(response, label="create YouTube asset"), label="create YouTube asset")
    asset_id = item.get("id")
    if not isinstance(asset_id, int):
        raise CheckFailure("create response did not include integer item.id")
    return asset_id


def request_youtube_download(
    client: httpx.Client, *, asset_id: int, mode: str | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if mode is not None:
        payload["download_mode"] = mode
    response = client.post(f"/assets/youtubes/{asset_id}/download-request", json=payload)
    _require_status(response, 200, label=f"request download for asset {asset_id}")
    return _json(response, label=f"request download for asset {asset_id}")


def cancel_youtube_download_request(client: httpx.Client, *, asset_id: int) -> None:
    response = client.patch(
        f"/assets/youtubes/{asset_id}/download",
        json={"download_requested": False},
    )
    _require_status(response, 200, label=f"cancel download request for asset {asset_id}")


def delete_youtube_download(client: httpx.Client, *, asset_id: int) -> dict[str, Any]:
    """DELETE the download, retrying while the file is still held open by this script.

    `run_download_delete_round_trip` calls `probe_media_url` immediately before this,
    which streams the same file the server is about to unlink. On Windows the server can
    still hold that handle a moment later, and the endpoint correctly reports 409 while
    that is true; production's own retry budget in file_delete.py (6 attempts * 0.25s =
    1.5s) is tuned for the unrelated batch purge path and is not always enough to outlast
    a handle this script itself just opened. Retry here instead, bounded and explicit, so
    a real regression still fails the step. See fast-domain#329.
    """
    response = client.delete(f"/assets/youtubes/{asset_id}/download")
    for attempt in range(2, DOWNLOAD_DELETE_RETRY_ATTEMPTS + 1):
        if response.status_code != 409:
            break
        time.sleep(DOWNLOAD_DELETE_RETRY_DELAY_SECONDS)
        response = client.delete(f"/assets/youtubes/{asset_id}/download")
    waited_seconds = DOWNLOAD_DELETE_RETRY_DELAY_SECONDS * (DOWNLOAD_DELETE_RETRY_ATTEMPTS - 1)
    _require_status(
        response,
        200,
        label=(
            f"delete download for asset {asset_id} "
            f"(retried up to {DOWNLOAD_DELETE_RETRY_ATTEMPTS} attempts over {waited_seconds:g}s)"
        ),
    )
    return _json(response, label=f"delete download for asset {asset_id}")
