from __future__ import annotations

from io import BytesIO

from PIL import Image
from repom.database import get_reusable_sync_transaction
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.sync_asset_ingestion_service import (
    SyncAssetIngestionService,
)


def _build_png_bytes(*, color: str = "red") -> bytes:
    image = Image.new("RGB", (24, 16), color=color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_create_or_link_image_from_bytes_reuses_existing_asset(configure_upload_dirs):
    image_bytes = _build_png_bytes()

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

    with get_reusable_sync_transaction() as session:
        service = SyncAssetIngestionService(session=session)
        reused = service.create_or_link_image_from_bytes(
            content=image_bytes,
            filename="cover-copy.png",
            group="anime",
            source="ani_dani",
        )
        repo = SyncAssetItemRepository(AssetItemModel, session=session)
        rows = repo.find(limit=10)
        reused_id = reused.id
        reused_storage_path = reused.storage_path
        first_row_meta = rows[0].meta

    assert reused_id == created_id
    assert created_storage_path.startswith("assets/anime/")
    assert reused_storage_path.startswith("assets/anime/")
    assert len(rows) == 1
    assert first_row_meta["source_domain"] == "ani_dani"


def test_create_or_link_image_from_bytes_persists_group_and_dimensions(configure_upload_dirs):
    image_bytes = _build_png_bytes(color="blue")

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
