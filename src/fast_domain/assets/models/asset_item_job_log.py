"""Per-asset job outcome log model."""
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from repom.custom_types import UTCDateTime
from repom.utility import get_plural_tablename
from sqlalchemy import JSON, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.repom import BaseModelAuto

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetItemJobLogModel(BaseModelAuto, use_created_at=True):
    """Audit log of terminal outcomes for unstable per-asset background jobs.

    Complements TaskLog rather than duplicating it: TaskLog records that a
    task ran (one row per invocation, including batched runs covering many
    assets), while this table records what happened to one asset (one row
    per asset per attempt). ``task_log_id`` links back to the TaskLog row
    that produced the attempt, when there was one.
    """

    __tablename__ = get_plural_tablename(__file__)

    asset_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={
            "description": (
                "Job kind: youtube_download, youtube_thumbnail_sync, "
                "link_screenshot_sync, link_site_check"
            )
        },
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={"description": "Terminal outcome: succeeded, failed, cancelled"},
    )
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="manual",
        info={"description": "What triggered the attempt: api, cron, manual"},
    )
    task_log_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        info={"description": "TaskLog id for the run that produced this attempt, if any"},
    )
    detail: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        info={"description": "Per-kind fields, e.g. download_mode, sizes, http_status"},
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        UTCDateTime, nullable=True, default=None
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        UTCDateTime, nullable=True, default=None
    )

    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="job_logs",
    )

    __table_args__ = (
        Index("ix_asset_item_job_logs_asset_item_id_id", "asset_item_id", "id"),
        Index("ix_asset_item_job_logs_kind_id", "kind", "id"),
    )
