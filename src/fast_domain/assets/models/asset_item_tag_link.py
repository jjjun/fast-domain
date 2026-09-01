from typing import TYPE_CHECKING

from repom.utility import get_plural_tablename
from sqlalchemy import ForeignKey, Index, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.repom import BaseModelAuto

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel
    from fast_domain.assets.models.asset_item_tag import AssetItemTagModel


class AssetItemTagLinkModel(BaseModelAuto):
    __tablename__ = get_plural_tablename(__file__)

    asset_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    asset_item_tag_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_item_tags.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="tag_links",
        overlaps="tags,items",
    )
    tag: Mapped["AssetItemTagModel"] = relationship(
        back_populates="tag_links",
        overlaps="tags,items",
    )

    __table_args__ = (
        UniqueConstraint(
            "asset_item_id",
            "asset_item_tag_id",
            name="uq_asset_item_tag_link",
        ),
        Index(
            "ix_asset_item_tag_links_item_tag",
            "asset_item_id",
            "asset_item_tag_id",
        ),
        Index(
            "ix_asset_item_tag_links_tag_item",
            "asset_item_tag_id",
            "asset_item_id",
        ),
    )
