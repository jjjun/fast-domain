import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from tests.fixtures.assets import make_test_asset_item


@pytest.fixture
def link_asset(db_test):
    asset = make_test_asset_item(
        title="Official link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="Sample link asset",
    )
    db_test.add(asset)
    db_test.flush()

    link = AssetItemLinkModel(
        asset_item_id=asset.id,
        url="https://example.com",
        link_type="official_site",
        site_name="Example Site",
        description="Sample description",
    )
    db_test.add(link)
    db_test.commit()

    return asset


def _load_link_asset(db_test, asset_id: int) -> AssetItemModel:
    return db_test.execute(
        select(AssetItemModel)
        .options(selectinload(AssetItemModel.link))
        .where(AssetItemModel.id == asset_id)
        .execution_options(populate_existing=True)
    ).scalar_one()


def test_link_asset_relationship_persists_fields(db_test, link_asset):
    link_asset = _load_link_asset(db_test, link_asset.id)
    assert link_asset.type == AssetType.LINK
    assert link_asset.title == "Official link"
    assert link_asset.link is not None
    assert link_asset.link.url == "https://example.com"
    assert link_asset.link.link_type == "official_site"
    assert link_asset.link.site_name == "Example Site"
    assert link_asset.link.description == "Sample description"


def test_cascade_delete_asset_deletes_link(db_test, link_asset):
    link_asset = _load_link_asset(db_test, link_asset.id)
    link_id = link_asset.link.id

    db_test.delete(link_asset)
    db_test.commit()

    assert db_test.get(AssetItemLinkModel, link_id) is None


def test_update_link_information_persists(db_test, link_asset):
    link_asset = _load_link_asset(db_test, link_asset.id)
    link_asset.link.site_name = "Updated Site"
    link_asset.link.description = "Updated description"
    db_test.commit()

    db_test.expire_all()
    updated_asset = _load_link_asset(db_test, link_asset.id)
    assert updated_asset.link.site_name == "Updated Site"
    assert updated_asset.link.description == "Updated description"
