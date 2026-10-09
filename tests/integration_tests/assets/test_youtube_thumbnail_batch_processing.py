from __future__ import annotations

from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)
from tests.fixtures.assets import persist_youtube_asset


async def test_youtube_thumbnail_sync_service_syncs_a_mode_based_candidate_batch(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    items = 5
    youtubes = [
        await persist_youtube_asset(db_test, video_id=f"batchvid{i:03d}")
        for i in range(items)
    ]

    service = YoutubeThumbnailSyncService(session=db_test)
    monkeypatch.setattr(service.fetch_client, "fetch", lambda item: b"fake image bytes")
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


async def test_youtube_thumbnail_sync_service_batch_statement_count_is_bounded(
    db_test,
    configure_upload_dirs,
    monkeypatch,
    statement_counter,
):
    """A multi-item candidate batch must not re-SELECT (plus the `asset_item`
    `selectin` load) on every later item's commit (fast-domain#354).
    """
    items = 5
    for i in range(items):
        await persist_youtube_asset(db_test, video_id=f"batchvid{i:03d}")

    service = YoutubeThumbnailSyncService(session=db_test)
    monkeypatch.setattr(service.fetch_client, "fetch", lambda item: b"fake image bytes")
    monkeypatch.setattr(
        service,
        "_save_thumbnail",
        lambda youtube, image_bytes: f"assets/youtube/thumb_{youtube.video_id}.jpg",
    )

    engine = db_test.bind
    with statement_counter(engine) as counter:
        results = service.sync_thumbnails(mode="new", limit=items)

    assert len(results) == items
    assert all(result.status == "synced" for result in results)
    # Bounded and linear in `items`: a batch's per-item processing must not
    # re-SELECT the rest of the still-pending batch (plus its `asset_item`
    # `selectin` relationship) on every item's commit.
    # The committed attempt marker adds one transaction per item.
    assert counter.count <= 3 + 5 * items
