import pytest
from sqlalchemy.dialects import postgresql

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
    SyncAssetItemRepository,
)
from fast_domain.assets.services.asset_source import normalize_asset_source
from fast_domain.exceptions import ValidationError


def test_normalize_asset_source_trims_whitespace():
    assert normalize_asset_source("  ani_dani  ") == "ani_dani"


@pytest.mark.parametrize("source", [None, "", " \t\n "])
def test_normalize_asset_source_rejects_blank_values(source):
    with pytest.raises(ValidationError, match="source is required"):
        normalize_asset_source(source)


def test_sync_and_async_asset_repositories_build_matching_exclude_source_filters():
    params = AssetItemFilterParams(exclude_source=["markdown_editor", "legacy"])
    async_repo = AssetItemRepository(AssetItemModel)
    sync_repo = SyncAssetItemRepository(AssetItemModel)

    async_filters = async_repo._build_filters(params)
    sync_filters = sync_repo._build_filters(params)

    assert [
        str(filter_.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        for filter_ in async_filters
    ] == [
        str(filter_.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        for filter_ in sync_filters
    ]
