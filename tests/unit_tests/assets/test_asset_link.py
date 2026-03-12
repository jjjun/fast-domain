import pytest

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from tests.fixtures.assets import make_test_asset_item


class TestAssetItemLink:
    @pytest.fixture
    def link_asset(self, db_test):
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

    def test_create_link_asset(self, link_asset):
        assert link_asset.type == AssetType.LINK
        assert link_asset.title == "Official link"
        assert link_asset.link is not None
        assert link_asset.link.url == "https://example.com"

    def test_link_asset_to_dict(self, link_asset):
        data = link_asset.to_dict()

        assert data["type"] == "link"
        assert data["url"] == "https://example.com"
        assert data["link_type"] == "official_site"
        assert data["site_name"] == "Example Site"
        assert data["description"] == "Sample description"
        assert data["type_id"] == link_asset.link.id

    def test_cascade_delete_asset_deletes_link(self, db_test, link_asset):
        link_id = link_asset.link.id

        db_test.delete(link_asset)
        db_test.commit()

        assert db_test.get(AssetItemLinkModel, link_id) is None

    def test_link_asset_has_no_url_field_in_asset_item(self, link_asset):
        assert not hasattr(link_asset, "url") or link_asset.__table__.columns.get("url") is None

        data = link_asset.to_dict()
        assert "url" in data
        assert data["url"] == "https://example.com"

    def test_update_link_information(self, db_test, link_asset):
        link_asset.link.site_name = "Updated Site"
        link_asset.link.description = "Updated description"
        db_test.commit()

        db_test.expire_all()
        updated_asset = db_test.get(AssetItemModel, link_asset.id)
        assert updated_asset.link.site_name == "Updated Site"
        assert updated_asset.link.description == "Updated description"
