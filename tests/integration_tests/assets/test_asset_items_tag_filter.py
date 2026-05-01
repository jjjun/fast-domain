from __future__ import annotations

import pytest

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
from fast_domain.assets.repositories.asset_item import AssetItemFilterParams, AssetItemRepository


def _asset(
    *,
    title: str,
    identity_key: str,
    asset_type: AssetType = AssetType.LINK,
    source: str = "admin",
    note: str = "",
) -> AssetItemModel:
    return AssetItemModel(
        title=title,
        type=asset_type,
        identity_type="tag-filter-test",
        identity_key=identity_key,
        meta={},
        storage_path="",
        size_bytes=0,
        note=note,
        source=source,
    )


async def _seed_tagged_assets(async_db_test, asset_specs):
    tags_by_name: dict[str, AssetItemTagModel] = {}
    assets: list[AssetItemModel] = []

    for spec in asset_specs:
        asset = _asset(
            title=spec["title"],
            identity_key=spec["identity_key"],
            asset_type=spec.get("asset_type", AssetType.LINK),
            source=spec.get("source", "admin"),
            note=spec.get("note", ""),
        )
        assets.append(asset)
        for tag_name in spec.get("tags", []):
            tags_by_name.setdefault(tag_name, AssetItemTagModel(name=tag_name))

    async_db_test.add_all([*assets, *tags_by_name.values()])
    await async_db_test.flush()

    for asset, spec in zip(assets, asset_specs):
        for tag_name in spec.get("tags", []):
            async_db_test.add(
                AssetItemTagLinkModel(
                    asset_item_id=asset.id,
                    asset_item_tag_id=tags_by_name[tag_name].id,
                )
            )

    await async_db_test.commit()
    return assets


@pytest.mark.asyncio
async def test_asset_item_repository_filters_tags_with_or(async_db_test) -> None:
    await _seed_tagged_assets(
        async_db_test,
        [
            {"title": "Sample Asset", "identity_key": "repo-sample", "tags": ["sample"]},
            {"title": "BGM Asset", "identity_key": "repo-bgm", "tags": ["bgm"]},
            {"title": "Other Asset", "identity_key": "repo-other", "tags": ["other"]},
            {"title": "Untagged Asset", "identity_key": "repo-untagged"},
        ],
    )

    repo = AssetItemRepository(session=async_db_test)
    records = await repo.find(
        params=AssetItemFilterParams(tags=["bgm", "sample"]),
        order_by="id:asc",
        options=AssetItemRepository.detail_load_options(),
    )

    assert [record.title for record in records] == ["Sample Asset", "BGM Asset"]
    assert [[tag.name for tag in record.tags] for record in records] == [["sample"], ["bgm"]]


@pytest.mark.asyncio
async def test_asset_item_repository_combines_tags_with_type_and_source(async_db_test) -> None:
    await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Admin YouTube Sample",
                "identity_key": "repo-admin-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Admin Link Sample",
                "identity_key": "repo-admin-link-sample",
                "asset_type": AssetType.LINK,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Mine YouTube Sample",
                "identity_key": "repo-mine-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "mine",
                "tags": ["sample"],
            },
        ],
    )

    repo = AssetItemRepository(session=async_db_test)
    records = await repo.find(
        params=AssetItemFilterParams(
            type=AssetType.YOUTUBE,
            source="admin",
            tags=["sample"],
        ),
        order_by="id:asc",
    )

    assert [record.title for record in records] == ["Admin YouTube Sample"]


@pytest.mark.asyncio
async def test_assets_items_tags_query_filters_before_pagination(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {"title": "Earlier Unmatched", "identity_key": "api-unmatched", "tags": ["other"]},
            {"title": "First Sample", "identity_key": "api-sample-1", "tags": ["sample"]},
            {"title": "Second Sample", "identity_key": "api-sample-2", "tags": ["sample"]},
        ],
    )

    response = assets_api_client.get("/assets/items?tags=sample&order_by=id:asc&limit=1")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [assets[1].id]


@pytest.mark.asyncio
async def test_assets_items_tags_query_combines_with_type_and_source(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Admin YouTube Sample",
                "identity_key": "api-admin-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Admin YouTube BGM",
                "identity_key": "api-admin-youtube-bgm",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["bgm"],
            },
            {
                "title": "Admin Link Sample",
                "identity_key": "api-admin-link-sample",
                "asset_type": AssetType.LINK,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Mine YouTube Sample",
                "identity_key": "api-mine-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "mine",
                "tags": ["sample"],
            },
            {
                "title": "Admin YouTube Other",
                "identity_key": "api-admin-youtube-other",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["other"],
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items"
        "?type=youtube"
        "&source=admin"
        "&tags=bgm"
        "&tags=sample"
        "&order_by=id:asc"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [assets[0].id, assets[1].id]


@pytest.mark.asyncio
async def test_assets_items_blank_tags_query_preserves_unfiltered_behavior(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Blank Filter Sample",
                "identity_key": "api-blank-sample",
                "tags": ["sample"],
            },
            {"title": "Blank Filter Other", "identity_key": "api-blank-other", "tags": ["other"]},
        ],
    )

    response = assets_api_client.get("/assets/items?tags=&tags=%20&order_by=id:asc")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [asset.id for asset in assets]


def test_assets_items_openapi_exposes_tags_filter(assets_api_client) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    data = response.json()

    parameters = data["paths"]["/assets/items"]["get"]["parameters"]
    tags_param = next(param for param in parameters if param["name"] == "tags")

    assert tags_param["description"] == "Filter by tag names using OR"
    assert tags_param["schema"]["anyOf"][0]["type"] == "array"
    assert tags_param["schema"]["anyOf"][0]["items"]["type"] == "string"
