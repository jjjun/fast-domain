"""YouTube asset item model"""
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Optional

from repom.utility import get_plural_tablename
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy import (
    Enum as SQLEnum,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.repom import BaseModelAuto

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class ThumbnailSyncStatus(str, Enum):
    """Enumeration of thumbnail sync states."""
    NONE = "none"
    SYNCED = "synced"
    FAILED = "failed"
    MANUAL = "manual"


class YoutubeDownloadMode(str, Enum):
    """YouTube media download modes."""

    NORMAL = "normal"
    AUDIO_ONLY = "audio_only"
    VIDEO_ONLY = "video_only"
    SPLIT_AV = "split_av"


class YoutubeDownloadStatus(str, Enum):
    """YouTube media download states."""

    NONE = "none"
    QUEUED = "queued"
    PROCESSING = "processing"
    DOWNLOADED = "downloaded"
    FAILED = "failed"
    MANUAL = "manual"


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
        info={'description': 'サムネイル画像URL（外部URL）'}
    )
    thumbnail_storage_path: Mapped[Optional[str]] = mapped_column(
        String(512),
        nullable=True,
        default=None,
        info={'description': 'サムネイル画像のローカル保存パス'}
    )
    thumbnail_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'サムネイル最終同期日時'}
    )
    thumbnail_attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'サムネイル最終同期試行日時'}
    )
    thumbnail_retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'サムネイル同期の連続失敗リトライ回数'}
    )
    thumbnail_disabled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'サムネイル同期の自動再試行を停止した日時'}
    )
    thumbnail_disabled_reason: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={'description': 'サムネイル同期の自動再試行停止理由'}
    )
    thumbnail_sync_status: Mapped[ThumbnailSyncStatus] = mapped_column(
        SQLEnum(
            ThumbnailSyncStatus,
            name="thumbnailsyncstatus",
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=ThumbnailSyncStatus.NONE,
        info={'description': 'サムネイル同期状態 (none/synced/failed/manual)'}
    )
    download_requested: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        info={'description': 'Whether this YouTube asset should be downloaded'}
    )
    download_mode: Mapped[YoutubeDownloadMode] = mapped_column(
        SQLEnum(
            YoutubeDownloadMode,
            name="youtubedownloadmode",
            native_enum=False,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=YoutubeDownloadMode.NORMAL,
        info={'description': 'Download mode (normal/audio_only/video_only/split_av)'}
    )
    download_status: Mapped[YoutubeDownloadStatus] = mapped_column(
        SQLEnum(
            YoutubeDownloadStatus,
            name="youtubedownloadstatus",
            native_enum=False,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=YoutubeDownloadStatus.NONE,
        info={'description': 'Download status (none/queued/processing/downloaded/failed/manual)'}
    )
    download_task_log_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        info={'description': 'TaskLog ID for the latest API-triggered download request'}
    )
    download_arq_job_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        info={'description': 'ARQ job ID for the latest API-triggered download request'}
    )
    download_storage_path: Mapped[Optional[str]] = mapped_column(
        String(512),
        nullable=True,
        default=None,
        info={'description': 'Local path for a combined downloaded media file'}
    )
    download_audio_storage_path: Mapped[Optional[str]] = mapped_column(
        String(512),
        nullable=True,
        default=None,
        info={'description': 'Local path for an audio-only downloaded file'}
    )
    download_video_storage_path: Mapped[Optional[str]] = mapped_column(
        String(512),
        nullable=True,
        default=None,
        info={'description': 'Local path for a video-only downloaded file'}
    )
    download_requested_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'Timestamp when a client last requested download'}
    )
    download_started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'Timestamp when a worker last started download processing'}
    )
    download_finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'Timestamp when the latest download processing finished'}
    )
    download_attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'Last download attempt timestamp'}
    )
    download_retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'Consecutive failed download retry count'}
    )
    download_disabled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'Timestamp when automatic download retry was disabled'}
    )
    download_disabled_reason: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={'description': 'Reason automatic download retry was disabled'}
    )
    download_error: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={'description': 'Latest download error message'}
    )
    download_size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'Combined downloaded file size in bytes'}
    )
    download_audio_size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'Audio-only downloaded file size in bytes'}
    )
    download_video_size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={'description': 'Video-only downloaded file size in bytes'}
    )
    download_progress_percent: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
        default=None,
        info={'description': 'Latest yt-dlp download progress percent (0-100), best-effort'}
    )
    download_progress_stage: Mapped[Optional[str]] = mapped_column(
        String(16),
        nullable=True,
        default=None,
        info={'description': 'Latest yt-dlp download progress stage (audio/video/media)'}
    )
    download_progress_updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        info={'description': 'Timestamp when download progress was last recorded'}
    )

    # Relationship
    asset_item: Mapped["AssetItemModel"] = relationship(
        back_populates="youtube",
        lazy="selectin",
    )
