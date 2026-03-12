"""YouTube asset type strategy with YouTube Data API v3 integration"""
import re
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
from urllib.parse import urlparse, parse_qs
import requests
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.assets.models.asset_item import AssetType, AssetItemModel
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.exceptions import ValidationError, DuplicateResourceError, ServiceError


class YoutubeStrategy(AssetTypeStrategy):
    """YouTube type specific logic with API integration"""

    def __init__(
        self,
        api_key: Optional[str] = None,
        metadata_fetcher=None,
    ):
        """Initialize with optional YouTube API key

        Args:
            api_key: YouTube Data API v3 key (取得は app.toml から)
        """
        self.api_key = api_key
        self.metadata_fetcher = metadata_fetcher

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params
    ) -> AssetItemModel:
        """YouTube アセット作成"""
        # パラメータ取得
        youtube_url: str = type_specific_params.get("youtube_url", "").strip()

        if not youtube_url:
            raise ValidationError("youtube_url is required for YouTube asset")

        metadata = metadata or {}

        # YouTube API からメタデータ取得
        youtube_metadata = self.fetch_metadata(youtube_url=youtube_url)
        if not youtube_metadata:
            raise ValidationError("Failed to extract video ID from YouTube URL")
        identity_type, identity_key = AssetIdentityService.build_youtube_identity(
            youtube_metadata["video_id"]
        )
        await AssetIdentityService.ensure_unique_identity(
            service.asset_repo,
            identity_type,
            identity_key,
        )

        # タイトルが指定されていない場合、YouTube API から取得したタイトルを使用
        if not title:
            title = youtube_metadata.get("title", "")
            if not title:
                # API からも取得できない場合は video_id をタイトルにする
                title = f"YouTube Video: {youtube_metadata['video_id']}"

        # バリデーション
        try:
            self.validate_create({
                "title": title,
                "youtube_url": youtube_url,
            })
        except ValueError as e:
            raise ValidationError(str(e)) from e

        try:
            # メタデータに生成時刻を追加
            meta = dict(metadata)
            meta.update({
                "created_at": datetime.now().isoformat(),
                "source": "youtube",
            })

            # AssetItemYoutube 作成
            youtube_model = AssetItemYoutubeModel(
                video_id=youtube_metadata["video_id"],
                youtube_url=youtube_metadata["youtube_url"],
                channel_name=youtube_metadata.get("channel_name", ""),
                duration_ms=youtube_metadata.get("duration_ms", 0),
                thumbnail_url=youtube_metadata.get("thumbnail_url", ""),
            )

            # AssetItem 作成
            asset_item = AssetItemModel(
                title=title,
                type=AssetType.YOUTUBE,
                identity_type=identity_type,
                identity_key=identity_key,
                meta=meta,
                storage_path="",
                size_bytes=0,
                note=note,
            )

            service.session.add(asset_item)
            await service.session.flush()

            youtube_model.asset_item_id = asset_item.id
            service.session.add(youtube_model)
            await service.session.commit()

            await service.session.refresh(asset_item)
            await service.session.refresh(youtube_model)

            return asset_item

        except Exception as e:
            await service.session.rollback()

            if isinstance(e, (ValidationError, DuplicateResourceError)):
                raise
            raise ServiceError(f"Failed to create YouTube asset: {str(e)}") from e

    def validate_create(self, data: Dict[str, Any]) -> None:
        """YouTube 作成時のバリデーション"""
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        # youtube_url は必須
        if 'youtube_url' not in data or not data['youtube_url']:
            raise ValueError("youtube_url is required")

        # YouTube URL の形式チェック
        video_id = self._extract_video_id(data['youtube_url'])
        if not video_id:
            raise ValueError("Invalid YouTube URL format")

        # duration_ms は非負であるべき
        if 'duration_ms' in data and data['duration_ms'] < 0:
            raise ValueError("duration_ms must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        """YouTube 更新時のバリデーション"""
        # youtube_url が指定された場合は形式チェック
        if 'youtube_url' in data and data['youtube_url']:
            video_id = self._extract_video_id(data['youtube_url'])
            if not video_id:
                raise ValueError("Invalid YouTube URL format")

        if 'duration_ms' in data and data['duration_ms'] is not None and data['duration_ms'] < 0:
            raise ValueError("duration_ms must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        """YouTube 固有フィールドの更新を適用"""
        if not asset_item.youtube:
            return

        field_mapping = {
            'video_id': 'video_id',
            'youtube_url': 'youtube_url',
            'channel_name': 'channel_name',
            'duration_ms': 'duration_ms',
            'thumbnail_url': 'thumbnail_url',
        }

        for field, attr in field_mapping.items():
            if field in update_data and update_data[field] is not None:
                setattr(asset_item.youtube, attr, update_data[field])

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        """YouTube API からメタデータを取得

        Args:
            youtube_url: YouTube 動画URL (required)
            video_id: YouTube 動画ID (optional, youtube_url から抽出可能)

        Returns:
            メタデータ辞書（video_id, channel_name, duration_ms, thumbnail_url）
            API key がない、または API 呼び出し失敗の場合は最小限のデータを返す
        """
        youtube_url = kwargs.get('youtube_url')
        video_id = kwargs.get('video_id')

        if not video_id and youtube_url:
            video_id = self._extract_video_id(youtube_url)

        if not video_id:
            return None

        # API key がない場合は最小限のデータのみ返す
        if not self.api_key:
            return {
                'video_id': video_id,
                'youtube_url': youtube_url or f"https://www.youtube.com/watch?v={video_id}",
                'title': "",
                'channel_name': "",
                'duration_ms': 0,
                'thumbnail_url': f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
            }

        # YouTube API 呼び出し
        try:
            metadata = self._fetch_from_api(video_id)
            return {
                'video_id': video_id,
                'youtube_url': youtube_url or f"https://www.youtube.com/watch?v={video_id}",
                'title': metadata.get('title', ""),
                'channel_name': metadata.get('channel_name', ""),
                'duration_ms': metadata.get('duration_ms', 0),
                'thumbnail_url': metadata.get('thumbnail_url', f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg"),
            }
        except Exception:
            # API 呼び出し失敗時はフォールバック
            return {
                'video_id': video_id,
                'youtube_url': youtube_url or f"https://www.youtube.com/watch?v={video_id}",
                'title': "",
                'channel_name': "",
                'duration_ms': 0,
                'thumbnail_url': f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
            }

    def _extract_video_id(self, url: str) -> Optional[str]:
        """YouTube URL から video_id を抽出

        対応形式:
        - https://www.youtube.com/watch?v=VIDEO_ID
        - https://youtu.be/VIDEO_ID
        - https://www.youtube.com/embed/VIDEO_ID

        Args:
            url: YouTube URL

        Returns:
            video_id or None
        """
        if not url:
            return None

        # パターン1: youtube.com/watch?v=...
        match = re.search(r'[?&]v=([a-zA-Z0-9_-]{11})', url)
        if match:
            return match.group(1)

        # パターン2: youtu.be/...
        match = re.search(r'youtu\.be/([a-zA-Z0-9_-]{11})', url)
        if match:
            return match.group(1)

        # パターン3: youtube.com/embed/...
        match = re.search(r'youtube\.com/embed/([a-zA-Z0-9_-]{11})', url)
        if match:
            return match.group(1)

        return None

    def _fetch_from_api(self, video_id: str) -> Dict[str, Any]:
        """YouTube Data API v3 からメタデータを取得

        Args:
            video_id: YouTube 動画ID

        Returns:
            メタデータ辞書

        Raises:
            Exception: API 呼び出し失敗
        """
        if self.metadata_fetcher is not None:
            video_info = self.metadata_fetcher(video_id)
        else:
            response = requests.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={
                    "part": "snippet,contentDetails",
                    "id": video_id,
                    "key": self.api_key,
                },
                timeout=10,
            )
            response.raise_for_status()
            payload = response.json()
            items = payload.get("items") or []
            if not items:
                raise ValueError(f"YouTube video not found: {video_id}")

            item = items[0]
            snippet = item.get("snippet", {})
            thumbnails = snippet.get("thumbnails", {})
            content_details = item.get("contentDetails", {})
            video_info = {
                "title": snippet.get("title", ""),
                "channel_title": snippet.get("channelTitle", ""),
                "duration_seconds": int(
                    self._parse_iso8601_duration(
                        content_details.get("duration", "PT0S")
                    ).total_seconds()
                ),
                "thumbnail_url": (
                    thumbnails.get("maxres", {}).get("url")
                    or thumbnails.get("high", {}).get("url")
                    or thumbnails.get("medium", {}).get("url")
                    or thumbnails.get("default", {}).get("url")
                    or ""
                ),
            }

        return {
            'title': video_info.get('title', ""),
            'channel_name': video_info.get('channel_name', video_info.get('channel_title', "")),
            'duration_ms': video_info.get('duration_ms', video_info.get('duration_seconds', 0) * 1000),
            'thumbnail_url': video_info.get('thumbnail_url', ""),
        }

    @staticmethod
    def _parse_iso8601_duration(value: str) -> timedelta:
        match = re.fullmatch(
            r"PT(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?",
            value or "",
        )
        if not match:
            return timedelta(0)

        parts = {key: int(amount or 0) for key, amount in match.groupdict().items()}
        return timedelta(
            hours=parts["hours"],
            minutes=parts["minutes"],
            seconds=parts["seconds"],
        )
