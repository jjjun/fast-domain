from datetime import datetime, timezone
from unittest.mock import MagicMock

from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.assets.services.asset_job_log_service import record_asset_job_outcome


def test_record_asset_job_outcome_adds_one_row_with_expected_fields():
    session = MagicMock()
    started_at = datetime(2026, 9, 3, 12, 0, tzinfo=timezone.utc)
    finished_at = datetime(2026, 9, 3, 12, 0, 5, tzinfo=timezone.utc)

    result = record_asset_job_outcome(
        session,
        asset_item_id=7,
        kind="youtube_download",
        status="succeeded",
        source="api",
        detail={"download_mode": "audio_only"},
        task_log_id=42,
        started_at=started_at,
        finished_at=finished_at,
    )

    session.add.assert_called_once_with(result)
    assert isinstance(result, AssetItemJobLogModel)
    assert result.asset_item_id == 7
    assert result.kind == "youtube_download"
    assert result.status == "succeeded"
    assert result.source == "api"
    assert result.detail == {"download_mode": "audio_only"}
    assert result.task_log_id == 42
    assert result.started_at == started_at
    assert result.finished_at == finished_at


def test_record_asset_job_outcome_defaults_source_and_detail():
    session = MagicMock()

    result = record_asset_job_outcome(
        session,
        asset_item_id=3,
        kind="link_site_check",
        status="failed",
    )

    assert result.source == "manual"
    assert result.detail == {}
    assert result.task_log_id is None
    assert result.started_at is None
    assert result.finished_at is None
