from datetime import datetime

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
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


@pytest.mark.asyncio
@pytest.mark.parametrize("read_method", ["get_by_id", "find", "get_by_identity"])
async def test_asset_item_repository_preserves_pending_mutation_before_read(
    async_db_test,
    read_method,
):
    asset = make_test_asset_item(
        title="Original title",
        type=AssetType.LINK,
        storage_path="",
    )
    async_db_test.add(asset)
    await async_db_test.commit()

    repo = AssetItemRepository(session=async_db_test)
    asset.title = "Pending edit"

    if read_method == "get_by_id":
        refreshed = await repo.get_by_id(asset.id)
    elif read_method == "find":
        refreshed = (await repo.find(filters=[AssetItemModel.id == asset.id], limit=1))[0]
    else:
        refreshed = await repo.get_by_identity(asset.identity_type, asset.identity_key)

    assert refreshed is asset
    assert refreshed.title == "Pending edit"

    await async_db_test.commit()
    await async_db_test.refresh(asset)

    assert asset.title == "Pending edit"


@pytest.mark.parametrize("read_method", ["get_by_id", "find", "get_by_identity"])
def test_sync_asset_item_repository_preserves_pending_mutation_before_read(
    db_test,
    read_method,
):
    asset = make_test_asset_item(
        title="Original title",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.commit()

    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)
    asset.title = "Pending edit"

    if read_method == "get_by_id":
        refreshed = repo.get_by_id(asset.id)
    elif read_method == "find":
        refreshed = repo.find(filters=[AssetItemModel.id == asset.id], limit=1)[0]
    else:
        refreshed = repo.get_by_identity(asset.identity_type, asset.identity_key)

    assert refreshed is asset
    assert refreshed.title == "Pending edit"

    db_test.commit()
    db_test.expire_all()

    assert db_test.get(AssetItemModel, asset.id).title == "Pending edit"


@pytest.mark.asyncio
async def test_asset_item_repository_detail_options_refresh_identity_map(async_db_test):
    asset = make_test_asset_item(
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
    )
    tag = AssetItemTagModel(name="sample")
    async_db_test.add_all([asset, tag])
    await async_db_test.flush()
    async_db_test.add(
        AssetItemTagLinkModel(asset_item_id=asset.id, asset_item_tag_id=tag.id)
    )
    await async_db_test.commit()

    repo = AssetItemRepository(session=async_db_test)
    cached = await repo.get_by_id(asset.id)
    assert cached.tags == []

    detailed = await repo.get_by_id(
        asset.id,
        options=AssetItemRepository.detail_load_options(),
    )

    assert detailed is cached
    assert [loaded_tag.name for loaded_tag in detailed.tags] == ["sample"]


def test_sync_asset_item_repository_detail_options_refresh_identity_map(db_test):
    asset = make_test_asset_item(
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
    )
    tag = AssetItemTagModel(name="sample")
    db_test.add_all([asset, tag])
    db_test.flush()
    db_test.add(AssetItemTagLinkModel(asset_item_id=asset.id, asset_item_tag_id=tag.id))
    db_test.commit()

    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)
    cached = repo.get_by_id(asset.id)
    assert cached.tags == []

    detailed = repo.get_by_id(
        asset.id,
        options=SyncAssetItemRepository.detail_load_options(),
    )

    assert detailed is cached
    assert [loaded_tag.name for loaded_tag in detailed.tags] == ["sample"]


def test_sync_asset_item_repository_get_by_identity_refreshes_existing_instance(db_test):
    asset = make_test_asset_item(
        title="Original title",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.commit()

    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)
    cached = repo.get_by_identity(asset.identity_type, asset.identity_key)

    with Session(bind=db_test.connection()) as update_session:
        update_session.execute(
            update(AssetItemModel)
            .where(AssetItemModel.id == asset.id)
            .values(title="Updated title")
        )

    refreshed = repo.get_by_identity(asset.identity_type, asset.identity_key)

    assert cached is refreshed
    assert refreshed.title == "Updated title"


@pytest.mark.asyncio
async def test_asset_item_repository_get_by_ids_includes_soft_deleted_with_tag_joinedload(
    async_db_test,
):
    active = make_test_asset_item(
        title="Active",
        type=AssetType.LINK,
        storage_path="",
    )
    deleted = make_test_asset_item(
        title="Deleted",
        type=AssetType.LINK,
        storage_path="",
    )
    tag = AssetItemTagModel(name="sample")
    async_db_test.add_all([active, deleted, tag])
    await async_db_test.flush()

    async_db_test.add_all(
        [
            AssetItemTagLinkModel(asset_item_id=active.id, asset_item_tag_id=tag.id),
            AssetItemTagLinkModel(asset_item_id=deleted.id, asset_item_tag_id=tag.id),
        ]
    )
    deleted.deleted_at = datetime.now()
    await async_db_test.commit()

    repo = AssetItemRepository(session=async_db_test)
    results = await repo.get_by_ids(
        [active.id, deleted.id],
        options=AssetItemRepository.bulk_detail_load_options(),
    )

    assert [asset.id for asset in results] == sorted([active.id, deleted.id])
    results_by_id = {asset.id: asset for asset in results}
    assert [tag.name for tag in results_by_id[active.id].tags] == ["sample"]
    assert [tag.name for tag in results_by_id[deleted.id].tags] == ["sample"]


def test_sync_asset_item_repository_get_by_identity_uses_id_ascending_order(db_test):
    first = make_test_asset_item(
        title="First",
        type=AssetType.LINK,
        storage_path="",
        identity_type="url",
        identity_key="https://example.com/shared",
    )
    second = make_test_asset_item(
        title="Second",
        type=AssetType.LINK,
        storage_path="",
        identity_type="url",
        identity_key="https://example.com/shared",
    )
    db_test.add_all([first, second])
    db_test.commit()

    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)

    assert repo.get_by_identity("url", "https://example.com/shared").id == first.id


def test_sync_asset_item_repository_get_by_identity_respects_include_deleted(db_test):
    asset = make_test_asset_item(
        title="Deleted",
        type=AssetType.LINK,
        storage_path="",
        identity_type="url",
        identity_key="https://example.com/deleted",
    )
    db_test.add(asset)
    db_test.flush()
    asset.deleted_at = datetime.now()
    db_test.commit()

    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)

    assert repo.get_by_identity("url", "https://example.com/deleted") is None
    assert (
        repo.get_by_identity(
            "url",
            "https://example.com/deleted",
            include_deleted=True,
        ).id
        == asset.id
    )


@pytest.mark.parametrize(
    ("identity_type", "identity_key"),
    [("", "identity-key"), ("identity-type", "")],
)
def test_sync_asset_item_repository_get_by_identity_returns_none_for_empty_identity(
    db_test,
    monkeypatch,
    identity_type,
    identity_key,
):
    repo = SyncAssetItemRepository(AssetItemModel, session=db_test)

    def fail_if_queried(*args, **kwargs):
        raise AssertionError("find_one should not be called for an empty identity")

    monkeypatch.setattr(repo, "find_one", fail_if_queried)

    assert repo.get_by_identity(identity_type, identity_key) is None
