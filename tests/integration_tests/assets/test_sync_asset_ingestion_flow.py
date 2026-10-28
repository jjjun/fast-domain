from __future__ import annotations

import pytest
from repom.database import get_reusable_sync_transaction
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.services.sync_asset_ingestion_service import (
    SyncAssetIngestionService,
)
from fast_domain.config import config
from tests.fixtures.images import png_bytes


@pytest.fixture
def clean_sync_ingestion_assets():
    asset_ids = []
    yield asset_ids
    with get_reusable_sync_transaction() as session:
        for asset_id in asset_ids:
            asset = session.get(AssetItemModel, asset_id)
            if asset is not None:
                session.query(AssetItemImageModel).filter_by(
                    asset_item_id=asset_id
                ).delete(synchronize_session=False)
                session.delete(asset)


def test_create_or_link_image_from_bytes_reuses_existing_asset(
    configure_upload_dirs,
    clean_sync_ingestion_assets,
):
    image_bytes = png_bytes(size=(24, 16))

    with get_reusable_sync_transaction() as session:
        service = SyncAssetIngestionService(session=session)
        created = service.create_or_link_image_from_bytes(
            content=image_bytes,
            filename="cover.png",
            group="anime",
            metadata={"source_domain": "ani_dani"},
            source="ani_dani",
        )
        created_id = created.id
        created_storage_path = created.storage_path
        created_identity_key = created.identity_key
        clean_sync_ingestion_assets.append(created_id)

    with get_reusable_sync_transaction() as session:
        service = SyncAssetIngestionService(session=session)
        reused = service.create_or_link_image_from_bytes(
            content=image_bytes,
            filename="cover-copy.png",
            group="anime",
            source="ani_dani",
        )
        rows = session.execute(
            select(AssetItemModel).where(
                AssetItemModel.identity_key == created_identity_key
            )
        ).scalars().all()
        reused_id = reused.id
        reused_storage_path = reused.storage_path
        first_row_meta = rows[0].meta

    assert reused_id == created_id
    assert created_storage_path.startswith("assets/anime/")
    assert reused_storage_path.startswith("assets/anime/")
    assert len(rows) == 1
    assert first_row_meta["source_domain"] == "ani_dani"


def test_create_or_link_image_from_bytes_persists_group_and_dimensions(
    configure_upload_dirs,
    clean_sync_ingestion_assets,
):
    image_bytes = png_bytes(size=(24, 16), color="blue")

    with get_reusable_sync_transaction() as session:
        service = SyncAssetIngestionService(session=session)
        asset = service.create_or_link_image_from_bytes(
            content=image_bytes,
            filename="episode.png",
            group="anime",
            metadata={"source_kind": "episode_thumbnail"},
            source="ani_dani",
        )
        asset_id = asset.id
        clean_sync_ingestion_assets.append(asset_id)

    with get_reusable_sync_transaction() as session:
        stored = session.execute(
            select(AssetItemModel)
            .options(selectinload(AssetItemModel.image))
            .where(AssetItemModel.id == asset_id)
            .execution_options(populate_existing=True)
        ).scalar_one()
        assert stored is not None
        assert stored.storage_path.startswith("assets/anime/")
        assert stored.meta["source_kind"] == "episode_thumbnail"
        assert stored.image is not None
        assert stored.image.width == 24
        assert stored.image.height == 16


def test_create_or_link_image_from_bytes_stores_root_relative_path_behind_symlinked_data_path(
    symlinked_data_path,
    clean_sync_ingestion_assets,
):
    image_bytes = png_bytes(size=(24, 16), color="green")

    with get_reusable_sync_transaction() as session:
        service = SyncAssetIngestionService(session=session)
        asset = service.create_or_link_image_from_bytes(
            content=image_bytes,
            filename="cover.png",
            group="anime",
            source="ani_dani",
        )
        asset_id = asset.id
        storage_path = asset.storage_path
        clean_sync_ingestion_assets.append(asset_id)

    assert storage_path.startswith("assets/anime/assets_anime_")
    stored = config.files.resolve_storage_path(config.data_path, storage_path)
    assert stored.read_bytes() == image_bytes
