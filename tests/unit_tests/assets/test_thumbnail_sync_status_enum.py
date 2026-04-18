"""Tests for ThumbnailSyncStatus enum persistence alignment.

Verifies that the SQLAlchemy SQLEnum column uses lowercase values
(matching migration and existing DB data) rather than uppercase member names.
"""

import pytest

from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
)


class TestThumbnailSyncStatusValues:
    """Verify enum values are lowercase, matching the migration."""

    def test_enum_values_are_lowercase(self):
        assert ThumbnailSyncStatus.NONE.value == "none"
        assert ThumbnailSyncStatus.SYNCED.value == "synced"
        assert ThumbnailSyncStatus.FAILED.value == "failed"
        assert ThumbnailSyncStatus.MANUAL.value == "manual"

    def test_enum_lookup_by_value_works(self):
        assert ThumbnailSyncStatus("none") is ThumbnailSyncStatus.NONE
        assert ThumbnailSyncStatus("synced") is ThumbnailSyncStatus.SYNCED
        assert ThumbnailSyncStatus("failed") is ThumbnailSyncStatus.FAILED
        assert ThumbnailSyncStatus("manual") is ThumbnailSyncStatus.MANUAL


class TestSQLEnumColumnUsesValues:
    """Verify SQLEnum column is configured to use value-based persistence.

    Without values_callable, SQLAlchemy uses member names (NONE, SYNCED, …).
    With values_callable, it uses the enum values (none, synced, …) which
    aligns with both the migration (server_default='none') and existing DB data.
    """

    def test_column_enums_are_lowercase(self):
        col_type = AssetItemYoutubeModel.__table__.c.thumbnail_sync_status.type
        assert list(col_type.enums) == ["none", "synced", "failed", "manual"]

    def test_str_comparison_with_lowercase_value_works(self):
        # ThumbnailSyncStatus is a str mixin, so == "none" must hold
        assert ThumbnailSyncStatus.NONE == "none"
        assert ThumbnailSyncStatus.SYNCED == "synced"
        assert ThumbnailSyncStatus.FAILED == "failed"
        assert ThumbnailSyncStatus.MANUAL == "manual"

    def test_model_explicit_status_is_set(self):
        yt = AssetItemYoutubeModel(
            asset_item_id=1,
            video_id="abc",
            youtube_url="https://www.youtube.com/watch?v=abc",
            channel_name="",
            duration_ms=0,
            thumbnail_url="",
            thumbnail_sync_status=ThumbnailSyncStatus.NONE,
        )
        assert yt.thumbnail_sync_status is ThumbnailSyncStatus.NONE
        assert yt.thumbnail_sync_status == "none"
