from datetime import datetime, timezone

from fast_domain.assets.strategies.base import AssetTypeStrategy


def test_stamp_meta_uses_aware_utc_created_at():
    meta = AssetTypeStrategy._stamp_meta({}, source="link")

    assert datetime.fromisoformat(meta["created_at"]).tzinfo == timezone.utc
