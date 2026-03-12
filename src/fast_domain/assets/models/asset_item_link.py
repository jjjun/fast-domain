"""External link asset item model"""
from typing import TYPE_CHECKING

from sqlalchemy import (
    Integer,
    String,
    Text,
    ForeignKey,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repom import BaseModelAuto
from repom.utility import get_plural_tablename

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


# リンク種別の選択肢
LINK_TYPE_CHOICES = (
    "official_site",    # 公式サイト
    "review",          # レビューサイト
    "reference",       # 参考資料
    "goods",           # グッズ販売
    "wiki",            # Wikipedia等
    "streaming",       # 配信サービス
    "news",            # ニュース記事
    "social",          # SNS
    "other",           # その他
)

# Export as list for validation
VALID_LINK_TYPES = list(LINK_TYPE_CHOICES)


class AssetItemLinkModel(BaseModelAuto):
    """外部リンク（公式サイト、レビュー等）の詳細情報を保存するモデル"""

    __tablename__ = get_plural_tablename(__file__)

    asset_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("asset_items.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        info={'description': '親アセットID'}
    )
    url: Mapped[str] = mapped_column(
        String(2048),
        nullable=False,
        info={'description': '外部リンクURL'}
    )
    link_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="other",
        info={'description': f'リンク種別 ({", ".join(LINK_TYPE_CHOICES)})'}
    )
    site_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="",
        info={'description': 'サイト名（任意、後でサーバ側で取得可能）'}
    )
    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={'description': '説明（任意、後でサーバ側で取得可能）'}
    )

    # Relationship
    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="link",
        lazy="selectin",
    )
