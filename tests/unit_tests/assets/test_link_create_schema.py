import pytest
from pydantic import ValidationError

from fast_domain.assets.schemas.asset_item import AssetItemLinkCreate


class TestAssetItemLinkCreateSchema:
    def test_create_with_all_fields(self):
        schema = AssetItemLinkCreate(
            title="Test Title",
            url="https://example.com",
            link_type="official_site",
            site_name="Example Site",
            description="Test description",
            note="Test note",
            meta={"key": "value"},
        )

        assert schema.title == "Test Title"
        assert schema.url == "https://example.com"
        assert schema.link_type == "official_site"
        assert schema.site_name == "Example Site"
        assert schema.description == "Test description"
        assert schema.note == "Test note"
        assert schema.meta == {"key": "value"}

    def test_create_with_minimal_fields(self):
        schema = AssetItemLinkCreate(url="https://example.com")

        assert schema.title is None
        assert schema.url == "https://example.com"
        assert schema.link_type == "other"
        assert schema.site_name is None
        assert schema.description is None
        assert schema.note == ""
        assert schema.meta == {}

    def test_url_is_required(self):
        with pytest.raises(ValidationError) as exc_info:
            AssetItemLinkCreate(title="Test")

        errors = exc_info.value.errors()
        assert any(error["loc"] == ("url",) for error in errors)

    def test_default_values(self):
        schema = AssetItemLinkCreate(url="https://example.com")

        assert schema.link_type == "other"
        assert schema.note == ""
        assert schema.meta == {}
