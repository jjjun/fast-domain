"""YouTube asset item model"""
from typing import TYPE_CHECKING

from sqlalchemy import (
    Integer,
    String,
    ForeignKey,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repom import BaseModelAuto
from repom.utility import get_plural_tablename

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetItemYoutubeModel(BaseModelAuto):
    """YouTube 動画の詳細情報を保存するモデル"""

    __tablename__ = get_plural_tablename(__file__)

    asset_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_items.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        info={'description': '親アセットID'}
    )
    video_id: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        info={'description': 'YouTube 動画ID (例: dQw4w9WgXcQ)'}
    )
    youtube_url: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={'description': 'YouTube 動画URL'}
    )
    channel_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="",
        info={'description': 'YouTubeチャンネル名'}
    )
    duration_ms: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': '動画の再生時間（ミリ秒）'}
    )
    thumbnail_url: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="",
        info={'description': 'サムネイル画像URL'}
    )

    # Relationship
    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="youtube",
        lazy="selectin",
    )
