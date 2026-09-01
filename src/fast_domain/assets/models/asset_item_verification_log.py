from typing import TYPE_CHECKING

from repom.utility import get_plural_tablename
from sqlalchemy import JSON, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.repom import BaseModelAuto

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetItemVerificationLogModel(BaseModelAuto, use_created_at=True):
    """Audit log for asset metadata verification runs."""

    __tablename__ = get_plural_tablename(__file__)

    asset_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    client_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    verified_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    diff_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="verification_logs",
    )
