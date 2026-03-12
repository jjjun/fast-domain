from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import TYPE_CHECKING

from repom import BaseModelAuto
from repom.utility import get_plural_tablename

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetItemVideoModel(BaseModelAuto):
    __tablename__ = get_plural_tablename(__file__)

    asset_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    codec: Mapped[str] = mapped_column(String(50), nullable=False, default="")

    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="video",
    )
