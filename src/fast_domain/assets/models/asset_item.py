from enum import Enum
from typing import Optional, List, TYPE_CHECKING

from sqlalchemy import (
    Integer,
    String,
    Text,
    JSON,
    CheckConstraint,
    Enum as SQLEnum,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repom import BaseModelAuto
from repom.mixins.soft_delete import SoftDeletableMixin
from repom.utility import get_plural_tablename

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
    from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
    from fast_domain.assets.models.asset_item_image import AssetItemImageModel
    from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
    from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
    from fast_domain.assets.models.asset_item_voice import AssetItemVoiceModel
    from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
    from fast_domain.assets.models.asset_item_link import AssetItemLinkModel


class AssetType(str, Enum):
    """アセットの種類を定義する列挙型"""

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
    """マルチメディアアセットを表現するモデル"""

    __tablename__ = get_plural_tablename(__file__)

    title: Mapped[str] = mapped_column(String(255), nullable=False, info={"description": "アセットのタイトル"})
    type: Mapped[AssetType] = mapped_column(
        SQLEnum(AssetType, values_callable=AssetType.get_values),
        nullable=False,
        info={"description": "アセットの種類"},
    )
    identity_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="",
        info={"description": "アセット識別子の種類"},
    )
    identity_key: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="",
        info={"description": "アセット識別子の値"},
    )
    meta: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        comment="共通メタデータ（アップロード元情報など）",
        info={"description": "共通メタデータ（アップロード元情報など）"},
    )
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False, info={"description": "ファイルの保存パス"})
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, info={"description": "ファイルサイズ（バイト）"})
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", info={"description": "アセット全般のメモ・説明"})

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
        data = {
            "id": self.id,
            "title": self.title,
            "type": self.type.value,
            "identity_type": self.identity_type,
            "identity_key": self.identity_key,
            "note": self.note,
            "meta": self.meta if self.meta else {},
            "storage_path": self.storage_path,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

        if self.type == AssetType.AUDIO and self.audio:
            data["duration_ms"] = self.audio.duration_ms
            data["type_id"] = self.audio.id
        elif self.type == AssetType.VIDEO and self.video:
            data["width"] = self.video.width
            data["height"] = self.video.height
            data["fps"] = self.video.fps
            data["duration_ms"] = self.video.duration_ms
            data["codec"] = self.video.codec
            data["type_id"] = self.video.id
        elif self.type == AssetType.VOICE and self.voice:
            data["actor_name"] = self.voice.actor_name
            data["character_name"] = self.voice.character_name
            data["text"] = self.voice.text
            data["duration_ms"] = self.voice.duration_ms
            data["type_id"] = self.voice.id
        elif self.type == AssetType.IMAGE and self.image:
            data["width"] = self.image.width
            data["height"] = self.image.height
            data["type_id"] = self.image.id
        elif self.type == AssetType.YOUTUBE and self.youtube:
            data["video_id"] = self.youtube.video_id
            data["youtube_url"] = self.youtube.youtube_url
            data["channel_name"] = self.youtube.channel_name
            data["duration_ms"] = self.youtube.duration_ms
            data["thumbnail_url"] = self.youtube.thumbnail_url
            data["type_id"] = self.youtube.id
        elif self.type == AssetType.LINK and self.link:
            data["url"] = self.link.url
            data["link_type"] = self.link.link_type
            data["site_name"] = self.link.site_name
            data["description"] = self.link.description
            data["type_id"] = self.link.id

        if self.tags:
            data["tags"] = [tag.to_dict() for tag in self.tags]

        return data
