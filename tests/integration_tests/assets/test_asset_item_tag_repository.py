import pytest

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.repositories.asset_item_tag import (
    AssetItemTagFilterParams,
    AssetItemTagRepository,
)


@pytest.mark.asyncio
async def test_asset_item_tag_repository_get_by_ids_returns_requested_tags_and_ignores_unknown_ids(
    async_db_test,
):
    first = AssetItemTagModel(name="zeta")
    second = AssetItemTagModel(name="alpha")
    async_db_test.add_all([first, second])
    await async_db_test.commit()

    repo = AssetItemTagRepository(session=async_db_test)
    unknown_id = first.id + second.id + 1000
    results = await repo.get_by_ids([first.id, second.id, unknown_id])

    # get_by_ids now delegates to find_by_ids, so results follow
    # default_order_by ("name:asc") rather than insertion/id order.
    assert [tag.id for tag in results] == [second.id, first.id]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "expected_name"),
    [
        ("%", "percent%tag"),
        ("_", "underscore_tag"),
        ("ordinary", "ordinary-tag"),
    ],
)
async def test_asset_item_tag_repository_escapes_like_wildcards(
    async_db_test,
    query,
    expected_name,
):
    async_db_test.add_all(
        [
            AssetItemTagModel(name="percent%tag"),
            AssetItemTagModel(name="underscore_tag"),
            AssetItemTagModel(name="ordinary-tag"),
            AssetItemTagModel(name="unrelated"),
        ]
    )
    await async_db_test.commit()

    tags = await AssetItemTagRepository(session=async_db_test).find(
        params=AssetItemTagFilterParams(name=query),
        order_by="name:asc",
        limit=10,
    )

    assert [tag.name for tag in tags] == [expected_name]


def test_asset_item_tag_list_rejects_long_filter(assets_api_client):
    response = assets_api_client.get("/assets/tags", params={"name": "x" * 257})

    assert response.status_code == 422
