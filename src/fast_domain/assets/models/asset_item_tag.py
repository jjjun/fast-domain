from typing import TYPE_CHECKING, List

from repom import BaseModelAuto
from repom.utility import get_plural_tablename
from sqlalchemy import CheckConstraint, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel
    from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel


class AssetItemTagModel(BaseModelAuto):
    __tablename__ = get_plural_tablename(__file__)

    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, default="")

    items: Mapped[List["AssetItemModel"]] = relationship(
        secondary="asset_item_tag_links",
        back_populates="tags",
        lazy="noload",
        overlaps="tag_links",
    )
    tag_links: Mapped[List["AssetItemTagLinkModel"]] = relationship(
        back_populates="tag",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="noload",
        overlaps="items,tags",
    )

    __table_args__ = (
        CheckConstraint("name != ''", name="ck_asset_item_tags_name_not_empty"),
        Index("ix_asset_item_tags_lower_name", func.lower(name)),
    )
