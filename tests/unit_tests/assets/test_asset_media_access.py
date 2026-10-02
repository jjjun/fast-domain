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


@pytest.mark.parametrize(
    ("visibility", "user_role", "is_active", "expected_error"),
    [
        pytest.param(AssetVisibility.PUBLIC, None, True, None, id="public-anonymous"),
        pytest.param(
            AssetVisibility.AUTHENTICATED,
            None,
            True,
            AuthenticationRequiredError,
            id="authenticated-requires-login",
        ),
        pytest.param(
            AssetVisibility.AUTHENTICATED,
            "user",
            False,
            AuthenticationRequiredError,
            id="authenticated-rejects-inactive-user",
        ),
        pytest.param(
            AssetVisibility.AUTHENTICATED, "user", True, None, id="authenticated-user"
        ),
        pytest.param(
            AssetVisibility.ADMIN,
            None,
            True,
            AuthenticationRequiredError,
            id="admin-requires-login",
        ),
        pytest.param(
            AssetVisibility.ADMIN,
            "user",
            True,
            PermissionDeniedError,
            id="admin-rejects-user",
        ),
        pytest.param(AssetVisibility.ADMIN, "admin", True, None, id="admin-user"),
    ],
)
def test_asset_media_access(visibility, user_role, is_active, expected_error) -> None:
    asset = make_test_asset_item(
        id=1, storage_path="", size_bytes=0, visibility=visibility
    )
    user = _user(role=user_role, is_active=is_active) if user_role is not None else None

    if expected_error is None:
        ensure_asset_media_access(asset, user)
    else:
        with pytest.raises(expected_error):
            ensure_asset_media_access(asset, user)
