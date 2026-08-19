from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.exceptions import ServiceError, ValidationError
from tests.fixtures.assets import make_test_asset_item

pytestmark = pytest.mark.anyio


def _build_asset():
    asset = make_test_asset_item(
        id=10,
        title="Official",
        type=AssetType.LINK,
        identity_type="normalized_url",
        identity_key="https://example.com",
        storage_path="",
        size_bytes=0,
        note="memo",
    )
    asset.link = AssetItemLinkModel(
        id=21,
        asset_item_id=10,
        url="https://example.com",
        link_type="official_site",
        site_name="Example",
        description="desc",
    )
    return asset


class _Statement:
    def __init__(self):
        self.options_payload = []
        self.filters = []

    def options(self, *options):
        self.options_payload.extend(options)
        return self

    def where(self, *filters):
        self.filters.extend(filters)
        return self


class _SyncSession:
    def __init__(self, asset=None):
        self.asset = asset
        self.statement = None

    def execute(self, statement):
        self.statement = statement
        return self

    def scalars(self):
        return self

    def first(self):
        return self.asset


async def test_create_asset_detail_serializes_created_asset(monkeypatch: pytest.MonkeyPatch):
    service = AssetCreateService(session=Mock())
    asset = _build_asset()
    service.create_asset = AsyncMock(return_value=asset)

    result = await service.create_asset_detail("link", url="https://example.com")

    assert result["id"] == 10
    assert result["type"] == "link"
    assert result["url"] == "https://example.com"
    service.create_asset.assert_awaited_once_with("link", url="https://example.com")


async def test_create_asset_requires_session():
    service = AssetCreateService(session=None)

    with pytest.raises(ServiceError):
        await service.create_asset("link", url="https://example.com")


async def test_create_asset_wraps_value_error_as_validation_error(monkeypatch: pytest.MonkeyPatch):
    service = AssetCreateService(session=Mock())
    strategy = Mock()
    strategy.create_asset = AsyncMock(side_effect=ValueError("broken input"))
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.StrategyFactory.get_strategy",
        lambda asset_type: strategy,
    )

    with pytest.raises(ValidationError, match="broken input"):
        await service.create_asset("link", url="https://example.com", source="unit")


async def test_create_asset_enqueues_verification_after_create(monkeypatch: pytest.MonkeyPatch):
    service = AssetCreateService(session=Mock())
    asset = _build_asset()
    asset.type = AssetType.AUDIO
    strategy = Mock()
    strategy.create_asset = AsyncMock(return_value=asset)
    enqueue_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.StrategyFactory.get_strategy",
        lambda asset_type: strategy,
    )
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.AssetVerificationDispatcher.enqueue_after_create",
        enqueue_mock,
    )

    result = await service.create_asset("audio", file=Mock(), source="unit")

    assert result is asset
    enqueue_mock.assert_awaited_once_with(asset)


def test_find_existing_uploaded_asset_loads_only_image_relation(
    monkeypatch: pytest.MonkeyPatch,
):
    statement = _Statement()
    session = _SyncSession(asset=_build_asset())
    loaded = []
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.select",
        lambda model: statement,
    )
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.selectinload",
        lambda relation: loaded.append(relation) or f"load:{relation.key}",
    )

    result = AssetCreateService._find_existing_uploaded_asset(
        session,
        asset_type=AssetType.IMAGE,
        identity_type="content_hash",
        identity_key="abc",
    )

    assert result is session.asset
    assert statement.options_payload == ["load:image"]


def test_find_existing_uploaded_asset_loads_only_video_relation(
    monkeypatch: pytest.MonkeyPatch,
):
    statement = _Statement()
    session = _SyncSession(asset=_build_asset())
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.select",
        lambda model: statement,
    )
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.selectinload",
        lambda relation: f"load:{relation.key}",
    )

    AssetCreateService._find_existing_uploaded_asset(
        session,
        asset_type=AssetType.VIDEO,
        identity_type="content_hash",
        identity_key="abc",
    )

    assert statement.options_payload == ["load:video"]
