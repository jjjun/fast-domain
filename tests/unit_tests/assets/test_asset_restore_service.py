from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.services.asset_restore_service import AsyncAssetRestoreService
from fast_domain.exceptions import ConflictError, ServiceError
from tests.fixtures.assets import make_test_asset_item

pytestmark = pytest.mark.anyio


def _build_restore_service():
    session = Mock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.refresh = AsyncMock()

    asset_repo = Mock()
    asset_repo.get_by_id = AsyncMock()
    asset_repo.get_by_identity = AsyncMock(return_value=None)

    service = AsyncAssetRestoreService(session=session)
    service.asset_repo = asset_repo
    return service, asset_repo, session


async def test_restore_asset_restores_deleted_asset():
    service, asset_repo, session = _build_restore_service()
    asset = make_test_asset_item(id=10)
    asset.soft_delete()
    asset_repo.get_by_id.return_value = asset

    result = await service.restore_asset(10)

    assert result.status == "restored"
    assert result.asset is asset
    assert asset.is_deleted is False
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


async def test_restore_asset_returns_not_found_when_missing():
    service, asset_repo, session = _build_restore_service()
    asset_repo.get_by_id.return_value = None

    result = await service.restore_asset(999)

    assert result.status == "not_found"
    assert result.asset is None
    session.commit.assert_not_awaited()
    session.rollback.assert_not_awaited()


async def test_restore_asset_skips_active_asset():
    service, asset_repo, session = _build_restore_service()
    asset = make_test_asset_item(id=10)
    asset_repo.get_by_id.return_value = asset

    result = await service.restore_asset(10)

    assert result.status == "skipped_not_deleted"
    assert result.asset is asset
    session.commit.assert_not_awaited()
    session.rollback.assert_not_awaited()


async def test_restore_asset_rejects_identity_held_by_active_asset():
    service, asset_repo, session = _build_restore_service()
    deleted_asset = make_test_asset_item(id=10, identity_key="shared-identity")
    deleted_asset.soft_delete()
    asset_repo.get_by_id.return_value = deleted_asset
    asset_repo.get_by_identity.return_value = make_test_asset_item(
        id=11,
        identity_type=deleted_asset.identity_type,
        identity_key=deleted_asset.identity_key,
    )

    with pytest.raises(ConflictError, match="An active asset already has identity"):
        await service.restore_asset(10)

    assert deleted_asset.is_deleted is True
    session.commit.assert_not_awaited()
    session.rollback.assert_not_awaited()


async def test_restore_asset_rolls_back_on_unexpected_error():
    service, asset_repo, session = _build_restore_service()
    asset_repo.get_by_id.side_effect = RuntimeError("boom")

    with pytest.raises(ServiceError):
        await service.restore_asset(10)

    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()
