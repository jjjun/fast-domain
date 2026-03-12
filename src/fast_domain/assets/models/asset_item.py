from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import CheckConstraint, Enum as SQLEnum, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repom import BaseModelAuto
from repom.mixins.soft_delete import SoftDeletableMixin
from repom.utility import get_plural_tablename

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
    from fast_domain.assets.models.asset_item_image import AssetItemImageModel
    from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
    from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
    from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
    from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
    from fast_domain.assets.models.asset_item_voice import AssetItemVoiceModel
    from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel


class AssetType(str, Enum):
    """Enumeration of supported generic asset types."""

    VOICE = "voice"
    AUDIO = "audio"
    VIDEO = "video"
    IMAGE = "image"
    YOUTUBE = "youtube"
    LINK = "link"

    @staticmethod
    def get_values(enum_class):
        return [e.value for e in enum_class]


class AssetItemModel(BaseModelAuto, SoftDeletableMixin, use_created_at=True, use_updated_at=True):
    """Core model representing a generic asset item."""

    __tablename__ = get_plural_tablename(__file__)

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"description": "Asset title"},
    )
    type: Mapped[AssetType] = mapped_column(
        SQLEnum(AssetType, values_callable=AssetType.get_values),
        nullable=False,
        info={"description": "Asset type"},
    )
    identity_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="",
        info={"description": "Canonical identity type"},
    )
    identity_key: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="",
        info={"description": "Canonical identity key"},
    )
    meta: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        comment="Arbitrary asset metadata stored as JSON.",
        info={"description": "Arbitrary asset metadata"},
    )
    storage_path: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        info={"description": "Stored file path"},
    )
    size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={"description": "Stored file size in bytes"},
    )
    note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={"description": "Free-form note"},
    )

    voice: Mapped[Optional["AssetItemVoiceModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )
    audio: Mapped[Optional["AssetItemAudioModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )
    image: Mapped[Optional["AssetItemImageModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )
    video: Mapped[Optional["AssetItemVideoModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )
    youtube: Mapped[Optional["AssetItemYoutubeModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )
    link: Mapped[Optional["AssetItemLinkModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )
    tag_links: Mapped[List["AssetItemTagLinkModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    tags: Mapped[List["AssetItemTagModel"]] = relationship(
        secondary="asset_item_tag_links",
        back_populates="items",
        lazy="selectin",
        overlaps="tag_links",
    )

    __table_args__ = (
        CheckConstraint("title != ''", name="ck_asset_items_title_not_empty"),
        CheckConstraint("identity_type != ''", name="ck_asset_items_identity_type_not_empty"),
        CheckConstraint("identity_key != ''", name="ck_asset_items_identity_key_not_empty"),
    )

    def to_dict(self):
        # Compatibility wrapper. The serialized response contract lives in
        # fast_domain.assets.serializers, not in the ORM model.
        from fast_domain.assets.serializers import serialize_asset_item

        return serialize_asset_item(self)
