"""External link asset item model"""
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Optional

from repom import BaseModelAuto
from repom.utility import get_plural_tablename
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy import (
    Enum as SQLEnum,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class SiteCheckStatus(str, Enum):
    """Enumeration of site health check states."""
    UNKNOWN = "unknown"
    OK = "ok"
    REDIRECT = "redirect"
    ERROR = "error"
    TIMEOUT = "timeout"


class ScreenshotSyncStatus(str, Enum):
    """Enumeration of screenshot sync states."""
    NONE = "none"
    SYNCED = "synced"
    FAILED = "failed"
    MANUAL = "manual"


# リンク種別の選択肢
VALID_LINK_TYPES = [
    "official_site",    # 公式サイト
    "review",          # レビューサイト
    "reference",       # 参考資料
    "goods",           # グッズ販売
    "wiki",            # Wikipedia等
    "streaming",       # 配信サービス
    "news",            # ニュース記事
    "social",          # SNS
    "other",           # その他
]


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
        info={'description': f'リンク種別 ({", ".join(VALID_LINK_TYPES)})'}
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

    # --- Site Health Check ---
    site_check_status: Mapped[SiteCheckStatus] = mapped_column(
        SQLEnum(
            SiteCheckStatus,
            name="sitecheckstatus",
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=SiteCheckStatus.UNKNOWN,
        info={'description': 'サイト死活確認状態 (unknown/ok/redirect/error/timeout)'}
    )
    site_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': '最終サイト確認日時'}
    )
    site_check_attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': '最終サイト確認試行日時'}
    )
    site_check_retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'サイト確認の連続失敗リトライ回数'}
    )
    site_check_disabled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'サイト確認の自動再試行を停止した日時'}
    )
    site_check_disabled_reason: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={'description': 'サイト確認の自動再試行停止理由'}
    )
    site_check_http_status: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        info={'description': '最終 HTTP ステータスコード'}
    )

    # --- Screenshot ---
    screenshot_storage_path: Mapped[Optional[str]] = mapped_column(
        String(512),
        nullable=True,
        default=None,
        info={'description': 'スクリーンショットのローカル保存パス'}
    )
    screenshot_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'スクリーンショット最終取得日時'}
    )
    screenshot_attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'スクリーンショット最終取得試行日時'}
    )
    screenshot_retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'スクリーンショット取得の連続失敗リトライ回数'}
    )
    screenshot_disabled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'スクリーンショット取得の自動再試行を停止した日時'}
    )
    screenshot_disabled_reason: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={'description': 'スクリーンショット取得の自動再試行停止理由'}
    )
    screenshot_sync_status: Mapped[ScreenshotSyncStatus] = mapped_column(
        SQLEnum(
            ScreenshotSyncStatus,
            name="screenshotsyncstatus",
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=ScreenshotSyncStatus.NONE,
        info={'description': 'スクリーンショット取得状態 (none/synced/failed/manual)'}
    )

    # Relationship
    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="link",
        lazy="selectin",
    )
