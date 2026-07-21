import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.repositories.asset_item import (
    AssetItemRepository,
    SyncAssetItemRepository,
)
from tests.fixtures.assets import make_test_asset_item


@pytest.mark.asyncio
async def test_asset_item_repository_get_by_id_refreshes_existing_instance(async_db_test):
    asset = make_test_asset_item(
        title="Original title",
        type=AssetType.LINK,
        storage_path="",
    )
    async_db_test.add(asset)
    await async_db_test.commit()

    repo = AssetItemRepository(session=async_db_test)
    cached = await repo.get_by_id(asset.id)

    async with AsyncSession(bind=async_db_test.bind) as update_session:
        await update_session.execute(
            update(AssetItemModel)
            .where(AssetItemModel.id == asset.id)
            .values(title="Updated title")
        )

    refreshed = await repo.get_by_id(asset.id)

    assert cached is refreshed
    assert refreshed.title == "Updated title"


def test_sync_asset_item_repository_get_by_id_refreshes_existing_instance(db_test):
    asset = make_test_asset_item(
        title="Original title",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.commit()

    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)
    cached = repo.get_by_id(asset.id)

    with Session(bind=db_test.connection()) as update_session:
        update_session.execute(
            update(AssetItemModel)
            .where(AssetItemModel.id == asset.id)
            .values(title="Updated title")
        )

    refreshed = repo.get_by_id(asset.id)

    assert cached is refreshed
    assert refreshed.title == "Updated title"
