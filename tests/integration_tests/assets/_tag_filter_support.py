from __future__ import annotations

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
)
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
from tests.fixtures.assets import make_test_asset_item


async def seed_tagged_assets(async_db_test, asset_specs):
    tags_by_name: dict[str, AssetItemTagModel] = {}
    assets: list[AssetItemModel] = []

    for spec in asset_specs:
        asset = make_test_asset_item(
            identity_type="tag-filter-test",
            meta={},
            storage_path="",
            size_bytes=0,
            title=spec["title"],
            identity_key=spec["identity_key"],
            type=spec.get("asset_type", AssetType.LINK),
            source=spec.get("source", "admin"),
            note=spec.get("note", ""),
            license_status=spec.get("license_status"),
            visibility=spec.get("visibility"),
        )
        assets.append(asset)
        for tag_name in spec.get("tags", []):
            tags_by_name.setdefault(tag_name, AssetItemTagModel(name=tag_name))

    async_db_test.add_all([*assets, *tags_by_name.values()])
    await async_db_test.flush()

    for asset, spec in zip(assets, asset_specs):
        for tag_name in spec.get("tags", []):
            async_db_test.add(
                AssetItemTagLinkModel(
                    asset_item_id=asset.id,
                    asset_item_tag_id=tags_by_name[tag_name].id,
                )
            )

    await async_db_test.commit()
    return assets
