from __future__ import annotations

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from tests.fixtures.assets import persist_youtube_asset


async def _asset(async_db_test) -> AssetItemModel:
    youtube = await persist_youtube_asset(async_db_test)
    return youtube.asset_item


async def test_list_job_logs_filters_by_asset_item_id_and_kind(
    assets_api_client,
    async_db_test,
) -> None:
    asset_a = await _asset(async_db_test)
    asset_b = await _asset(async_db_test)
    async_db_test.add_all([asset_a, asset_b])
    await async_db_test.flush()

    async_db_test.add_all(
        [
            AssetItemJobLogModel(
                asset_item_id=asset_a.id,
                kind="youtube_download",
                status="succeeded",
                source="api",
                detail={"download_mode": "audio_only"},
            ),
            AssetItemJobLogModel(
                asset_item_id=asset_a.id,
                kind="youtube_thumbnail_sync",
                status="failed",
                source="cron",
                detail={},
            ),
            AssetItemJobLogModel(
                asset_item_id=asset_b.id,
                kind="youtube_download",
                status="succeeded",
                source="cron",
                detail={},
            ),
        ]
    )
    await async_db_test.commit()

    response = assets_api_client.get(
        "/assets/job-logs", params={"asset_item_id": asset_a.id}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["kind"] for item in body["items"]} == {
        "youtube_download",
        "youtube_thumbnail_sync",
    }

    response = assets_api_client.get(
        "/assets/job-logs", params={"kind": "youtube_download"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["asset_item_id"] for item in body["items"]} == {asset_a.id, asset_b.id}


async def test_list_job_logs_orders_newest_first_by_default(
    assets_api_client,
    async_db_test,
) -> None:
    asset = await _asset(async_db_test)
    async_db_test.add(asset)
    await async_db_test.flush()

    first = AssetItemJobLogModel(
        asset_item_id=asset.id, kind="link_site_check", status="succeeded", source="cron"
    )
    async_db_test.add(first)
    await async_db_test.flush()
    second = AssetItemJobLogModel(
        asset_item_id=asset.id, kind="link_site_check", status="failed", source="cron"
    )
    async_db_test.add(second)
    await async_db_test.commit()

    response = assets_api_client.get(
        "/assets/job-logs", params={"asset_item_id": asset.id}
    )

    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == [second.id, first.id]


async def test_list_job_logs_pagination_and_include_count(
    assets_api_client,
    async_db_test,
) -> None:
    asset = await _asset(async_db_test)
    async_db_test.add(asset)
    await async_db_test.flush()

    async_db_test.add_all(
        [
            AssetItemJobLogModel(
                asset_item_id=asset.id,
                kind="link_screenshot_sync",
                status="succeeded",
                source="cron",
            )
            for _ in range(3)
        ]
    )
    await async_db_test.commit()

    response = assets_api_client.get(
        "/assets/job-logs",
        params={"asset_item_id": asset.id, "limit": 2, "offset": 0},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert len(body["items"]) == 2

    response = assets_api_client.get(
        "/assets/job-logs",
        params={"asset_item_id": asset.id, "include_count": False},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] is None
