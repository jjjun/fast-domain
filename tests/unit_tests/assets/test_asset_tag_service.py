from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.services.asset_tag_service import AssetTagService
from fast_domain.exceptions import ResourceNotFoundError, ServiceError, ValidationError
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
    tag_repo.get_by_names = AsyncMock(return_value=[])
    tag_repo.get_or_create = AsyncMock(return_value=new_tag)

    result = await service.add_tags(10, ["featured", "new"])

    assert result["added_count"] == 1
    assert result["added_tags"] == [{"id": 2, "name": "new"}]
    assert result["asset"]["id"] == 10
    tag_repo.get_or_create.assert_awaited_once_with("new")
    session.commit.assert_awaited_once()


async def test_add_tags_normalizes_names_before_lookup():
    service, asset_repo, tag_repo, session = _build_service()
    new_tag = AssetItemTagModel(id=2, name="featured")
    asset = make_test_asset_item(
        id=10,
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.tags = []

    asset_repo.get_by_id = AsyncMock(return_value=asset)
    tag_repo.get_by_names = AsyncMock(return_value=[])
    tag_repo.get_or_create = AsyncMock(return_value=new_tag)

    result = await service.add_tags(10, [" Featured "])

    tag_repo.get_by_names.assert_awaited_once_with(["featured"])
    tag_repo.get_or_create.assert_awaited_once_with("featured")
    assert result["added_tags"] == [{"id": 2, "name": "featured"}]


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
    session.commit.assert_not_awaited()
    tag_repo.save.assert_not_called()


async def test_update_tag_commits_once_on_success():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)
    tag_repo.get_by_name = AsyncMock(return_value=None)
    tag_repo.save = AsyncMock()

    result = await service.update_tag(5, name="renamed")

    assert result == {"id": 5, "name": "renamed"}
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_update_tag_not_found_rolls_back_without_commit():
    service, asset_repo, tag_repo, session = _build_service()
    tag_repo.get_by_id = AsyncMock(return_value=None)

    with pytest.raises(ResourceNotFoundError):
        await service.update_tag(5, name="renamed")

    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_update_tag_repository_failure_rolls_back_without_commit():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)
    tag_repo.save = AsyncMock(side_effect=Exception("boom"))

    with pytest.raises(ServiceError):
        await service.update_tag(5)

    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_delete_tag_returns_serialized_tag():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)
    tag_repo.remove = AsyncMock()

    result = await service.delete_tag(5)

    assert result == {"id": 5, "name": "featured"}
    tag_repo.remove.assert_awaited_once_with(tag)
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_delete_tag_not_found_rolls_back_without_commit():
    service, asset_repo, tag_repo, session = _build_service()
    tag_repo.get_by_id = AsyncMock(return_value=None)

    with pytest.raises(ResourceNotFoundError):
        await service.delete_tag(5)

    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_delete_tag_repository_failure_rolls_back_without_commit():
    service, asset_repo, tag_repo, session = _build_service()
    tag = AssetItemTagModel(id=5, name="featured")
    tag_repo.get_by_id = AsyncMock(return_value=tag)
    tag_repo.remove = AsyncMock(side_effect=Exception("boom"))

    with pytest.raises(ServiceError):
        await service.delete_tag(5)

    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_bulk_remove_tags_removes_associations_and_reports_failures():
    service, asset_repo, tag_repo, session = _build_service()
    tag_1 = AssetItemTagModel(id=1, name="featured")
    tag_2 = AssetItemTagModel(id=2, name="sample")
    tag_3 = AssetItemTagModel(id=3, name="unattached")
    asset = make_test_asset_item(
        id=10,
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.tags = [tag_1, tag_2]

    asset_repo.get_by_id = AsyncMock(side_effect=[asset, None])
    asset_repo.find_by_ids = AsyncMock(return_value=[asset])
    tag_repo.get_by_ids = AsyncMock(return_value=[tag_1, tag_3])

    result = await service.bulk_remove_tags(
        [
            {"asset_item_id": 10, "tag_ids": [1, 1, 3, 99]},
            {"asset_item_id": 404, "tag_ids": [1]},
        ]
    )

    assert [tag.id for tag in asset.tags] == [2]
    assert result["updated_items"][0]["id"] == 10
    assert result["updated_items"][0]["tags"] == [{"id": 2, "name": "sample"}]
    assert result["failed_pairs"] == [
        {"asset_item_id": 10, "tag_ids": [3], "reason": "tag_not_associated"},
        {"asset_item_id": 10, "tag_ids": [99], "reason": "tag_not_found"},
        {"asset_item_id": 404, "tag_ids": [1], "reason": "asset_not_found"},
    ]
    find_call = asset_repo.find_by_ids.await_args
    assert find_call.args == ([10, 404],)
    assert find_call.kwargs["include_deleted"] is False
    assert len(find_call.kwargs["options"]) == len(
        AssetItemRepository.bulk_detail_load_options()
    )
    tag_repo.get_by_ids.assert_awaited_once_with([1, 3, 99])
    asset_repo.get_by_id.assert_not_called()
    tag_repo.get_by_id.assert_not_called()
    session.commit.assert_awaited_once()


async def test_bulk_remove_tags_merges_duplicate_asset_pairs_in_request_order():
    service, asset_repo, tag_repo, session = _build_service()
    first_tag = AssetItemTagModel(id=1, name="first")
    second_tag = AssetItemTagModel(id=2, name="second")
    asset = make_test_asset_item(
        id=10,
        title="Asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    asset.tags = [first_tag, second_tag]
    asset_repo.find_by_ids = AsyncMock(return_value=[asset])
    tag_repo.get_by_ids = AsyncMock(return_value=[first_tag, second_tag])

    result = await service.bulk_remove_tags(
        [
            {"asset_item_id": 10, "tag_ids": [1]},
            {"asset_item_id": 10, "tag_ids": [2, 1]},
        ]
    )

    assert asset.tags == []
    assert [item["id"] for item in result["updated_items"]] == [10]
    assert result["failed_pairs"] == []
    tag_repo.get_by_ids.assert_awaited_once_with([1, 2])
    session.commit.assert_awaited_once()
