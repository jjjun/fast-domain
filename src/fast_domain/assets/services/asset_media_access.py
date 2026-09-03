"""Media delivery visibility policy for assets."""

from fast_domain.assets.models.asset_item import AssetItemModel, AssetVisibility
from fast_domain.auth.models import User
from fast_domain.exceptions import AuthenticationRequiredError, PermissionDeniedError


def ensure_asset_media_access(asset: AssetItemModel, current_user: User | None) -> None:
    """Raise a domain exception when current_user may not access asset media."""
    if asset.visibility == AssetVisibility.PUBLIC:
        return
    if current_user is None or not current_user.is_active:
        raise AuthenticationRequiredError("Not authenticated")
    if asset.visibility == AssetVisibility.AUTHENTICATED:
        return
    if asset.visibility == AssetVisibility.ADMIN and current_user.has_role("admin"):
        return
    raise PermissionDeniedError("Insufficient permissions")
