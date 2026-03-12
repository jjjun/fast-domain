from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.services.asset_tag_service import AssetTagService
from fast_domain.exceptions import ResourceNotFoundError, ValidationError
from tests.fixtures.assets import make_test_asset_item


pytestmark = pytest.mark.anyio


def _build_service():
    session = Mock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    asset_repo = Mock()
    tag_repo = Mock()

    service = AssetTagService(
        asset_repo=asset_repo,
        tag_repo=tag_repo,
        session=session,
    )
    return service, asset_repo, tag_repo, session


async def test_add_tags_skips_existing_names_and_serializes_result():
    service, asset_repo, tag_repo, session = _build_service()
    existing_tag = AssetItemTagModel(id=1, name="featured")
    new_tag = AssetItemTagModel(id=2, name="new")
    asset = make_test_asset_item(
        id=10,
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.tags = [existing_tag]

    asset_repo.get_by_id = AsyncMock(return_value=asset)
    tag_repo.get_or_create = AsyncMock(return_value=new_tag)

    result = await service.add_tags(10, ["featured", "new"])

    assert result["added_count"] == 1
    assert result["added_tags"] == [{"id": 2, "name": "new"}]
    assert result["asset"]["id"] == 10
    session.commit.assert_awaited_once()


async def test_add_tags_rejects_blank_names():
    service, asset_repo, tag_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.tags = []
    asset_repo.get_by_id = AsyncMock(return_value=asset)

    with pytest.raises(ValidationError):
        await service.add_tags(10, ["   "])

    session.rollback.assert_awaited_once()
    tag_repo.get_or_create.assert_not_called()


async def test_remove_tag_raises_when_tag_not_attached():
    service, asset_repo, tag_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.tags = []
    tag = AssetItemTagModel(id=2, name="missing")
    asset_repo.get_by_id = AsyncMock(return_value=asset)
    tag_repo.get_by_id = AsyncMock(return_value=tag)

    with pytest.raises(ResourceNotFoundError):
        await service.remove_tag(10, 2)

    session.rollback.assert_awaited_once()


async def test_get_tag_detail_returns_serialized_tag():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)

    result = await service.get_tag_detail(5)

    assert result == {"id": 5, "name": "featured"}


async def test_update_tag_rejects_duplicate_name():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)
    tag_repo.get_by_name = AsyncMock(return_value=AssetItemTagModel(id=8, name="existing"))

    with pytest.raises(ValidationError):
        await service.update_tag(5, name="existing")

    session.rollback.assert_awaited_once()
    tag_repo.save.assert_not_called()


async def test_delete_tag_returns_serialized_tag():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)
    tag_repo.remove = AsyncMock()

    result = await service.delete_tag(5)

    assert result == {"id": 5, "name": "featured"}
    tag_repo.remove.assert_awaited_once_with(tag)
