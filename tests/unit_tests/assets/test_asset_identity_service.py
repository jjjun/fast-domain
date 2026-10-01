from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.exceptions import DuplicateResourceError, ValidationError

pytestmark = pytest.mark.anyio


def test_normalize_url_removes_tracking_fragment_and_normalizes_shape():
    normalized = AssetIdentityService.normalize_url(
        "HTTPS://Example.COM/path/?utm_source=newsletter&keep=1#section"
    )

    assert normalized == "https://example.com/path?keep=1"


def test_build_link_identity_uses_normalized_url():
    identity_type, identity_key = AssetIdentityService.build_link_identity(
        "https://Example.com/path/?utm_campaign=test"
    )

    assert identity_type == "normalized_url"
    assert identity_key == "https://example.com/path"


def test_build_youtube_identity_rejects_blank_video_id():
    with pytest.raises(ValidationError):
        AssetIdentityService.build_youtube_identity("   ")


def test_build_file_identity_from_bytes_returns_content_hash():
    identity_type, identity_key = AssetIdentityService.build_file_identity_from_bytes(b"abc")

    assert identity_type == "content_hash"
    assert identity_key == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


async def test_ensure_unique_identity_allows_missing_duplicate():
    asset_repo = Mock()
    asset_repo.get_by_identity = AsyncMock(return_value=None)

    await AssetIdentityService.ensure_unique_identity(
        asset_repo,
        "normalized_url",
        "https://example.com/path",
    )

    asset_repo.get_by_identity.assert_awaited_once_with(
        identity_type="normalized_url",
        identity_key="https://example.com/path",
        include_deleted=True,
    )


async def test_ensure_unique_identity_can_ignore_soft_deleted_assets():
    asset_repo = Mock()
    asset_repo.get_by_identity = AsyncMock(return_value=None)

    await AssetIdentityService.ensure_unique_identity(
        asset_repo,
        "normalized_url",
        "https://example.com/path",
        include_deleted=False,
    )

    asset_repo.get_by_identity.assert_awaited_once_with(
        identity_type="normalized_url",
        identity_key="https://example.com/path",
        include_deleted=False,
    )


async def test_ensure_unique_identity_rejects_existing_deleted_or_active_asset():
    asset_repo = Mock()
    asset_repo.get_by_identity = AsyncMock(return_value=Mock(id=99))

    with pytest.raises(DuplicateResourceError):
        await AssetIdentityService.ensure_unique_identity(
            asset_repo,
            "normalized_url",
            "https://example.com/path",
            exclude_asset_id=10,
        )


def test_ensure_unique_identity_in_session_rejects_existing_row():
    existing = Mock(id=11)
    query = Mock()
    query.filter.return_value.first.return_value = existing
    session = Mock()
    session.query.return_value = query
    model_cls = Mock()
    model_cls.identity_type = Mock()
    model_cls.identity_key = Mock()

    with pytest.raises(DuplicateResourceError):
        AssetIdentityService.ensure_unique_identity_in_session(
            session,
            model_cls,
            "video_id",
            "abc123",
            exclude_asset_id=1,
        )
