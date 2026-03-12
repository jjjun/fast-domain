from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.schemas.asset_item import AssetItemLinkUpdate
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.exceptions import DuplicateResourceError, ResourceNotFoundError, ServiceError, ValidationError
from tests.fixtures.assets import make_test_asset_item


pytestmark = pytest.mark.anyio


def _build_service():
    session = Mock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    asset_repo = Mock()
    asset_repo.get_by_id = AsyncMock()
    asset_repo.get_by_identity = AsyncMock(return_value=None)
    asset_repo.save = AsyncMock()

    service = AssetItemService(asset_repo=asset_repo, session=session)
    return service, asset_repo, session


async def test_get_asset_detail_returns_serialized_link_asset():
    service, asset_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Official",
        type=AssetType.LINK,
        identity_type="normalized_url",
        identity_key="https://example.com",
        storage_path="",
        size_bytes=0,
        note="memo",
        meta={"source": "test"},
    )
    asset.link = AssetItemLinkModel(
        id=30,
        asset_item_id=10,
        url="https://example.com",
        link_type="official_site",
        site_name="Example",
        description="desc",
    )
    asset_repo.get_by_id.return_value = asset

    result = await service.get_asset_detail(10)

    assert result["id"] == 10
    assert result["type"] == "link"
    assert result["url"] == "https://example.com"
    assert result["link_type"] == "official_site"
    assert result["type_id"] == 30


async def test_get_asset_detail_raises_when_asset_missing():
    service, asset_repo, session = _build_service()
    asset_repo.get_by_id.return_value = None

    with pytest.raises(ResourceNotFoundError):
        await service.get_asset_detail(999)


async def test_update_asset_rejects_type_mismatch():
    service, asset_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Official",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.link = AssetItemLinkModel(
        id=20,
        asset_item_id=10,
        url="https://example.com",
        link_type="official_site",
        site_name="Example",
        description="desc",
    )
    asset_repo.get_by_id.return_value = asset
    update_model = Mock()
    update_model.type = "youtube"

    with pytest.raises(ValidationError):
        await service.update_asset(10, update_model)


async def test_update_asset_updates_link_and_identity_then_commits():
    service, asset_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Old title",
        type=AssetType.LINK,
        identity_type="normalized_url",
        identity_key="https://example.com/old",
        storage_path="",
        size_bytes=0,
        note="old",
    )
    asset.link = AssetItemLinkModel(
        id=21,
        asset_item_id=10,
        url="https://example.com/old",
        link_type="official_site",
        site_name="Old Site",
        description="old desc",
    )
    asset_repo.get_by_id.return_value = asset

    result = await service.update_asset(
        10,
        AssetItemLinkUpdate(
            type="link",
            title="  New title  ",
            url="https://Example.com/new/?utm_source=test",
            link_type="review",
            site_name="New Site",
            description="new desc",
            note="new note",
        ),
    )

    assert result is asset
    assert asset.title == "New title"
    assert asset.note == "new note"
    assert asset.link.url == "https://Example.com/new/?utm_source=test"
    assert asset.link.link_type == "review"
    assert asset.link.site_name == "New Site"
    assert asset.link.description == "new desc"
    assert asset.identity_type == "normalized_url"
    assert asset.identity_key == "https://example.com/new"
    asset_repo.save.assert_awaited_once_with(asset)
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_update_asset_rolls_back_when_identity_conflicts():
    service, asset_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Old title",
        type=AssetType.LINK,
        identity_type="normalized_url",
        identity_key="https://example.com/old",
        storage_path="",
        size_bytes=0,
    )
    asset.link = AssetItemLinkModel(
        id=21,
        asset_item_id=10,
        url="https://example.com/old",
        link_type="official_site",
        site_name="Old Site",
        description="old desc",
    )
    asset_repo.get_by_id.return_value = asset
    asset_repo.get_by_identity.return_value = Mock(id=99)

    with pytest.raises(DuplicateResourceError):
        await service.update_asset(
            10,
            AssetItemLinkUpdate(
                type="link",
                url="https://example.com/new",
            ),
        )

    asset_repo.save.assert_not_awaited()
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()


async def test_update_asset_requires_session():
    asset_repo = Mock()
    service = AssetItemService(asset_repo=asset_repo, session=None)

    with pytest.raises(ServiceError):
        await service.update_asset(10, AssetItemLinkUpdate(type="link"))
