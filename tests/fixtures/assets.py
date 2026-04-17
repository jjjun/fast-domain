from uuid import uuid4

from fast_domain.assets.models.asset_item import AssetItemModel, AssetVisibility


def make_test_asset_item(**kwargs) -> AssetItemModel:
    identity_type = kwargs.pop("identity_type", "test_asset_id")
    identity_key = kwargs.pop("identity_key", f"test:{uuid4().hex}")
    visibility = kwargs.pop("visibility", AssetVisibility.AUTHENTICATED)
    source = kwargs.pop("source", "")
    return AssetItemModel(
        identity_type=identity_type,
        identity_key=identity_key,
        visibility=visibility,
        source=source,
        **kwargs,
    )
