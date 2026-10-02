"""Tests for ThumbnailSyncStatus enum persistence alignment.

Verifies that the SQLAlchemy SQLEnum column uses lowercase values
(matching migration and existing DB data) rather than uppercase member names.
"""


from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
)


class TestThumbnailSyncStatusValues:
    """Verify enum values are lowercase, matching the migration."""


class TestSQLEnumColumnUsesValues:
    """Verify SQLEnum column is configured to use value-based persistence.

    Without values_callable, SQLAlchemy uses member names (NONE, SYNCED, …).
    With values_callable, it uses the enum values (none, synced, …) which
    aligns with both the migration (server_default='none') and existing DB data.
    """

    def test_column_enums_are_lowercase(self):
        col_type = AssetItemYoutubeModel.__table__.c.thumbnail_sync_status.type
        assert list(col_type.enums) == ["none", "synced", "failed", "manual"]
