import pytest

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagRepository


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
