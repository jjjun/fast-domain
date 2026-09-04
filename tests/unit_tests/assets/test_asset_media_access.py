import pytest

from fast_domain.assets.models.asset_item import AssetVisibility
from fast_domain.assets.services.asset_media_access import ensure_asset_media_access
from fast_domain.auth.models import User
from fast_domain.exceptions import AuthenticationRequiredError, PermissionDeniedError
from tests.fixtures.assets import make_test_asset_item


def _user(*, role: str = "user", is_active: bool = True) -> User:
    return User(
        id=1,
        email="test@example.com",
        hashed_password="hashed",
        role=role,
        tenant="default",
        display_name="Test User",
        is_active=is_active,
    )


def test_public_asset_allows_anonymous_access():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.PUBLIC
    )

    ensure_asset_media_access(asset, None)


def test_authenticated_asset_requires_login():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.AUTHENTICATED
    )

    with pytest.raises(AuthenticationRequiredError):
        ensure_asset_media_access(asset, None)


def test_authenticated_asset_rejects_inactive_user():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.AUTHENTICATED
    )

    with pytest.raises(AuthenticationRequiredError):
        ensure_asset_media_access(asset, _user(is_active=False))


def test_authenticated_asset_allows_active_user():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.AUTHENTICATED
    )

    ensure_asset_media_access(asset, _user())


def test_admin_asset_requires_login():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.ADMIN
    )

    with pytest.raises(AuthenticationRequiredError):
        ensure_asset_media_access(asset, None)


def test_admin_asset_rejects_non_admin_user():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.ADMIN
    )

    with pytest.raises(PermissionDeniedError):
        ensure_asset_media_access(asset, _user(role="user"))


def test_admin_asset_allows_admin_user():
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=AssetVisibility.ADMIN
    )

    ensure_asset_media_access(asset, _user(role="admin"))
