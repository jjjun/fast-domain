from __future__ import annotations

from sqlalchemy import event

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)


def _make_youtube_asset(
    db_test,
    *,
    video_id: str = "abc123xyz00",
) -> AssetItemYoutubeModel:
    asset = AssetItemModel(
        title="YouTube Thumbnail",
        type=AssetType.YOUTUBE,
        identity_type="youtube_video_id",
        identity_key=video_id,
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
    )
    db_test.add(asset)
    db_test.flush()

    youtube = AssetItemYoutubeModel(
        asset_item_id=asset.id,
        video_id=video_id,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        channel_name="Test",
        duration_ms=1000,
        thumbnail_url=f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
    )
    db_test.add(youtube)
    db_test.commit()
    return youtube


def test_youtube_thumbnail_sync_service_syncs_a_mode_based_candidate_batch(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    items = 5
    youtubes = [
        _make_youtube_asset(db_test, video_id=f"batchvid{i:03d}")
        for i in range(items)
    ]

    service = YoutubeThumbnailSyncService(session=db_test)
    monkeypatch.setattr(service, "_download_thumbnail", lambda youtube: b"fake image bytes")
    monkeypatch.setattr(
        service,
        "_save_thumbnail",
        lambda youtube, image_bytes: f"assets/youtube/thumb_{youtube.video_id}.jpg",
    )

    results = service.sync_thumbnails(mode="new", limit=items)

    assert len(results) == items
    assert all(result.status == "synced" for result in results)
    for youtube in youtubes:
        db_test.refresh(youtube)
        assert youtube.thumbnail_storage_path == f"assets/youtube/thumb_{youtube.video_id}.jpg"


def test_youtube_thumbnail_sync_service_batch_statement_count_is_bounded(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    """A multi-item candidate batch must not re-SELECT (plus the `asset_item`
    `selectin` load) on every later item's commit (fast-domain#354).
    """
    items = 5
    for i in range(items):
        _make_youtube_asset(db_test, video_id=f"batchvid{i:03d}")

    service = YoutubeThumbnailSyncService(session=db_test)
    monkeypatch.setattr(service, "_download_thumbnail", lambda youtube: b"fake image bytes")
    monkeypatch.setattr(
        service,
        "_save_thumbnail",
        lambda youtube, image_bytes: f"assets/youtube/thumb_{youtube.video_id}.jpg",
    )

    query_count = 0

    def count_queries(*_args) -> None:
        nonlocal query_count
        query_count += 1

    engine = db_test.bind
    event.listen(engine, "before_cursor_execute", count_queries)
    try:
        results = service.sync_thumbnails(mode="new", limit=items)
    finally:
        event.remove(engine, "before_cursor_execute", count_queries)

    assert len(results) == items
    assert all(result.status == "synced" for result in results)
    # Bounded and linear in `items`: a batch's per-item processing must not
    # re-SELECT the rest of the still-pending batch (plus its `asset_item`
    # `selectin` relationship) on every item's commit.
    assert query_count <= 3 + 4 * items
