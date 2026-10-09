from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError as PydanticValidationError

from fast_domain.assets.models.asset_item import (
    AssetLicenseStatus,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
)
from fast_domain.assets.schemas.asset_item import (
    AssetItemLinkCreate,
    AssetItemUpdate,
    AssetItemYoutubeCreate,
)
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.exceptions import ResourceNotFoundError, ServiceError
from tests.fixtures.assets import make_test_asset_item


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


async def test_list_assets_passes_filters_pagination_and_order_to_repo():
    service, asset_repo, session = _build_service()
    filter_params = AssetItemFilterParams(q="foo")
    asset_repo.count = AsyncMock(return_value=3)
    records = [
        make_test_asset_item(id=1, storage_path="", size_bytes=0),
        make_test_asset_item(id=2, storage_path="", size_bytes=0),
    ]
    asset_repo.find = AsyncMock(return_value=records)

    result_records, total = await service.list_assets(
        filter_params,
        pagination={"offset": 0, "limit": 10},
        order={"order_by": "id:asc"},
    )

    assert result_records == records
    assert total == 3
    asset_repo._build_filters.assert_not_called()
    asset_repo.count.assert_awaited_once_with(
        filters=None, params=filter_params, include_deleted=False
    )
    find_call = asset_repo.find.await_args
    assert find_call.kwargs["params"] is filter_params
    assert find_call.kwargs["filters"] is None
    assert find_call.kwargs["offset"] == 0
    assert find_call.kwargs["limit"] == 10
    assert find_call.kwargs["order_by"] == "id:asc"
    assert len(find_call.kwargs["options"]) == len(
        AssetItemRepository.detail_load_options()
    )


async def test_list_assets_include_count_false_skips_count_and_returns_none_total():
    service, asset_repo, session = _build_service()
    asset_repo.count = AsyncMock(return_value=99)
    records = [make_test_asset_item(id=1, storage_path="", size_bytes=0)]
    asset_repo.find = AsyncMock(return_value=records)

    result_records, total = await service.list_assets(
        None,
        pagination={"offset": 0, "limit": 10},
        order={},
        include_count=False,
    )

    assert result_records == records
    assert total is None
    asset_repo.count.assert_not_awaited()
    asset_repo.find.assert_awaited_once()


async def test_list_assets_include_count_false_with_deleted_only_still_includes_deleted():
    service, asset_repo, session = _build_service()
    asset_repo.count = AsyncMock(return_value=1)
    asset_repo.find = AsyncMock(return_value=[])

    _records, total = await service.list_assets(
        None,
        pagination={"offset": 0, "limit": 10},
        order={},
        deleted_only=True,
        include_count=False,
    )

    assert total is None
    asset_repo.count.assert_not_awaited()
    find_call = asset_repo.find.await_args
    assert find_call.kwargs["include_deleted"] is True
    assert len(find_call.kwargs["filters"]) == 1


async def test_list_assets_deleted_only_appends_filter_and_includes_deleted():
    service, asset_repo, session = _build_service()
    asset_repo.count = AsyncMock(return_value=1)
    asset_repo.find = AsyncMock(return_value=[])

    await service.list_assets(
        None,
        pagination={"offset": 0, "limit": 10},
        order={},
        deleted_only=True,
    )

    count_call = asset_repo.count.await_args
    assert count_call.kwargs["include_deleted"] is True
    assert len(count_call.kwargs["filters"]) == 1

    find_call = asset_repo.find.await_args
    assert find_call.kwargs["include_deleted"] is True
    assert len(find_call.kwargs["filters"]) == 1


async def test_update_asset_updates_only_title_and_note_then_commits():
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
        AssetItemUpdate(
            title="  New title  ",
            note="new note",
        ),
    )

    assert result is asset
    assert asset.title == "New title"
    assert asset.note == "new note"
    assert asset.identity_type == "normalized_url"
    assert asset.identity_key == "https://example.com/old"
    asset_repo.save.assert_awaited_once_with(asset)
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_update_asset_does_not_lose_common_fields_when_identity_check_refreshes():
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
        visibility=AssetVisibility.AUTHENTICATED,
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

    async def refresh_same_row(*args, **kwargs):
        asset.title = "Old title"
        asset.note = "old"
        asset.visibility = AssetVisibility.AUTHENTICATED
        return asset

    asset_repo.get_by_identity.side_effect = refresh_same_row

    result = await service.update_asset(
        10,
        AssetItemUpdate(
            title="  New title  ",
            note="new note",
            visibility=AssetVisibility.PUBLIC,
        ),
    )

    assert result is asset
    assert asset.title == "New title"
    assert asset.note == "new note"
    assert asset.visibility == AssetVisibility.PUBLIC
    asset_repo.save.assert_awaited_once_with(asset)
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_update_asset_updates_license_metadata_fields():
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
        AssetItemUpdate(
            license_status=AssetLicenseStatus.APPROVED,
            license_url="https://example.com/license",
            license_note="cleared for commercial use",
            attribution="Photo by Example",
        ),
    )

    assert result is asset
    assert asset.license_status == AssetLicenseStatus.APPROVED
    assert asset.license_url == "https://example.com/license"
    assert asset.license_note == "cleared for commercial use"
    assert asset.attribution == "Photo by Example"
    asset_repo.save.assert_awaited_once_with(asset)
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_update_asset_requires_session():
    asset_repo = Mock()
    service = AssetItemService(asset_repo=asset_repo, session=None)

    with pytest.raises(ServiceError):
        await service.update_asset(10, AssetItemUpdate())


async def test_update_asset_wraps_database_failure_with_safe_message():
    service, asset_repo, session = _build_service()
    asset = make_test_asset_item(
        id=10,
        title="Old title",
        type=AssetType.IMAGE,
        identity_type="content_hash",
        identity_key="image-key",
        storage_path="assets/general/image.png",
        size_bytes=1,
        note="",
    )
    asset_repo.get_by_id.return_value = asset
    error = RuntimeError("[SQL: UPDATE asset_items] /abs/path")
    asset_repo.save.side_effect = error

    with pytest.raises(ServiceError) as raised:
        await service.update_asset(10, AssetItemUpdate(title="Updated title"))

    assert str(raised.value) == "Failed to update asset"
    assert raised.value.__cause__ is error
    assert "SELECT" not in str(raised.value)
    assert "/abs/path" not in str(raised.value)


@pytest.mark.parametrize(
    "payload",
    [
        lambda: AssetItemUpdate(title="x" * 256),
        lambda: AssetItemUpdate(license_url="x" * 513),
        lambda: AssetItemYoutubeCreate(title="x" * 256, youtube_url="https://youtu.be/a"),
        lambda: AssetItemYoutubeCreate(title="ok", youtube_url="x" * 256),
        lambda: AssetItemLinkCreate(title="x" * 256, url="https://example.com"),
        lambda: AssetItemLinkCreate(title="ok", site_name="x" * 256, url="https://example.com"),
        lambda: AssetItemLinkCreate(title="ok", url="https://example.com", link_type="x" * 51),
        lambda: AssetItemLinkCreate(title="ok", url="https://example.com/" + "x" * 2049),
        lambda: AssetItemLinkCreate(title="ok", url="https://example.com/" + "x" * 510),
    ],
)
def test_asset_create_and_update_schemas_bound_database_strings(payload):
    with pytest.raises(PydanticValidationError):
        payload()


def test_asset_update_schema_rejects_type_specific_fields():
    with pytest.raises(PydanticValidationError):
        AssetItemUpdate(
            url="https://example.com/new",
        )


def test_asset_update_schema_rejects_invalid_license_status():
    with pytest.raises(PydanticValidationError):
        AssetItemUpdate(license_status="not_a_valid_status")
