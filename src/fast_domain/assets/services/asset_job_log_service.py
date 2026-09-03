"""Writer for asset_item_job_logs: terminal per-asset job outcomes.

Session-free of transaction control, following the `youtube_download_cleanup`
precedent: this only adds the row, it never commits. Callers add it inside
the same transaction as the asset-state change it describes, so the log row
and the state it records land atomically together.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel


def record_asset_job_outcome(
    session: Any,
    *,
    asset_item_id: int,
    kind: str,
    status: str,
    source: str = "manual",
    detail: dict | None = None,
    task_log_id: int | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> AssetItemJobLogModel:
    """Record one terminal outcome for a per-asset background job."""
    job_log = AssetItemJobLogModel(
        asset_item_id=asset_item_id,
        kind=kind,
        status=status,
        source=source,
        task_log_id=task_log_id,
        detail=detail or {},
        started_at=started_at,
        finished_at=finished_at,
    )
    session.add(job_log)
    return job_log
