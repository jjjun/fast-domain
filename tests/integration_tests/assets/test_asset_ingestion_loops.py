from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.services.asset_ingestion_loops import (
    sync_child_thumbnail_asset_links,
    sync_role_asset_links,
)
from fast_domain.repom import BaseModelAuto
from tests.fixtures.assets import make_test_asset_item


class _AssetIngestionLink(BaseModelAuto):
    # Module-level so Base.metadata includes the table before the DB fixture creates it.
    __tablename__ = "test_fast_domain_asset_ingestion_loop_links"

    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    child_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    asset_item_id: Mapped[int] = mapped_column(ForeignKey("asset_items.id"), nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_current_source: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_preferred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    display_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_missing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    selection_score: Mapped[float] = mapped_column(Float, nullable=False, default=0)

    asset_item: Mapped[AssetItemModel] = relationship()


def _create_asset(db_test):
    asset = make_test_asset_item(
        title="Asset",
        type=AssetType.IMAGE,
        storage_path="",
    )
    db_test.add(asset)
    db_test.flush()
    return asset


def test_sync_role_asset_links_flushes_reactivated_link_for_sql_read(db_test):
    now = datetime.now(UTC)
    asset = _create_asset(db_test)
    link = _AssetIngestionLink(
        parent_id=1,
        role="cover",
        source_url="https://example.com/cover.png",
        asset_item_id=asset.id,
        is_current_source=False,
        first_seen_at=now,
        last_seen_at=now,
        last_missing_at=now,
    )
    db_test.add(link)
    db_test.commit()

    sync_role_asset_links(
        session=db_test,
        parent_id=1,
        roles_and_urls=[("cover", "https://example.com/cover.png")],
        existing_links=[link],
        make_link=lambda *args: None,
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
    )

    visible_links = db_test.execute(
        select(_AssetIngestionLink).where(
            _AssetIngestionLink.parent_id == 1,
            _AssetIngestionLink.is_current_source.is_(True),
        )
    ).scalars().all()

    assert visible_links == [link]


def test_sync_child_thumbnail_asset_links_flushes_reactivated_link_for_sql_read(db_test):
    now = datetime.now(UTC)
    asset = _create_asset(db_test)
    link = _AssetIngestionLink(
        child_id=7,
        role="thumbnail",
        source_url="https://example.com/current.png",
        asset_item_id=asset.id,
        is_current_source=False,
        first_seen_at=now,
        last_seen_at=now,
        last_missing_at=now,
    )
    db_test.add(link)
    db_test.commit()

    sync_child_thumbnail_asset_links(
        session=db_test,
        records=[
            SimpleNamespace(
                id=7,
                thumbnail_url="https://example.com/current.png",
                status="ready",
            )
        ],
        existing_links=[link],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=lambda *args: None,
        role="thumbnail",
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
    )

    visible_links = db_test.execute(
        select(_AssetIngestionLink).where(
            _AssetIngestionLink.child_id == 7,
            _AssetIngestionLink.is_current_source.is_(True),
        )
    ).scalars().all()

    assert visible_links == [link]
