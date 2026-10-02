from __future__ import annotations

from datetime import datetime, timezone
from time import perf_counter

from sqlalchemy import select

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from tests.integration_tests.assets._tag_filter_support import seed_tagged_assets


async def test_assets_tags_bulk_remove_supports_partial_success(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Bulk Target",
                "identity_key": "api-bulk-target",
                "tags": ["sample", "bgm"],
            },
            {
                "title": "Bulk Other",
                "identity_key": "api-bulk-other",
                "tags": ["other"],
            },
        ],
    )
    tags = (
        (await async_db_test.execute(select(AssetItemTagModel)))
        .scalars()
        .all()
    )
    tag_ids = {tag.name: tag.id for tag in tags}

    response = assets_api_client.post(
        "/assets/tags/bulk-remove",
        json={
            "pairs": [
                {
                    "asset_item_id": assets[0].id,
                    "tag_ids": [
                        tag_ids["sample"],
                        tag_ids["sample"],
                        tag_ids["other"],
                    ],
                },
                {"asset_item_id": 999999, "tag_ids": [tag_ids["bgm"]]},
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["updated_items"]] == [assets[0].id]
    assert body["updated_items"][0]["tags"] == [{"id": tag_ids["bgm"], "name": "bgm"}]
    assert body["failed_pairs"] == [
        {
            "asset_item_id": assets[0].id,
            "tag_ids": [tag_ids["other"]],
            "reason": "tag_not_associated",
        },
        {
            "asset_item_id": 999999,
            "tag_ids": [tag_ids["bgm"]],
            "reason": "asset_not_found",
        },
    ]


async def test_assets_tags_bulk_remove_reports_soft_deleted_asset_not_found(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
        async_db_test,
        [{"title": "Deleted Bulk Target", "identity_key": "api-bulk-deleted", "tags": ["sample"]}],
    )
    asset = assets[0]
    asset.deleted_at = datetime.now(timezone.utc)
    await async_db_test.commit()
    tag = (
        await async_db_test.execute(
            select(AssetItemTagModel).where(AssetItemTagModel.name == "sample")
        )
    ).scalar_one()

    response = assets_api_client.post(
        "/assets/tags/bulk-remove",
        json={"pairs": [{"asset_item_id": asset.id, "tag_ids": [tag.id]}]},
    )

    assert response.status_code == 200
    assert response.json()["updated_items"] == []
    assert response.json()["failed_pairs"] == [
        {
            "asset_item_id": asset.id,
            "tag_ids": [tag.id],
            "reason": "asset_not_found",
        }
    ]


def test_assets_tags_bulk_remove_rejects_more_than_100_pairs(assets_api_client) -> None:
    response = assets_api_client.post(
        "/assets/tags/bulk-remove",
        json={
            "pairs": [
                {"asset_item_id": index + 1, "tag_ids": [1]} for index in range(101)
            ]
        },
    )

    assert response.status_code == 422
    assert "100" in response.text


async def test_assets_tags_bulk_remove_100_assets_uses_fewer_than_ten_queries(
    assets_api_client,
    async_db_test,
    record_property,
    statement_counter,
) -> None:
    tag_names = [f"bulk-tag-{index}" for index in range(5)]
    assets = await seed_tagged_assets(
        async_db_test,
        [
            {
                "title": f"Bulk Asset {index}",
                "identity_key": f"bulk-query-count-{index}",
                "tags": tag_names,
            }
            for index in range(100)
        ],
    )
    tags = (
        (await async_db_test.execute(select(AssetItemTagModel)))
        .scalars()
        .all()
    )
    tag_ids = [tag.id for tag in tags if tag.name in tag_names]
    engine = async_db_test.bind.sync_engine
    with statement_counter(engine) as counter:
        started_at = perf_counter()
        response = assets_api_client.post(
            "/assets/tags/bulk-remove",
            json={
                "pairs": [
                    {"asset_item_id": asset.id, "tag_ids": tag_ids} for asset in assets
                ]
            },
        )
        elapsed = perf_counter() - started_at

    assert response.status_code == 200
    assert counter.count < 10
    record_property("bulk_remove_100_assets_latency_seconds", elapsed)
    record_property("bulk_remove_100_assets_query_count", counter.count)
