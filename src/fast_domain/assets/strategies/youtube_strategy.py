"""YouTube asset type strategy with YouTube Data API v3 integration."""

import re
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import httpx
import requests

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError


class YoutubeStrategy(AssetTypeStrategy):
    """YouTube type specific logic with API integration."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        metadata_fetcher=None,
    ):
        self.api_key = api_key
        self.metadata_fetcher = metadata_fetcher

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params,
    ) -> AssetItemModel:
        youtube_url: str = type_specific_params.get("youtube_url", "").strip()

        if not youtube_url:
            raise ValidationError("youtube_url is required for YouTube asset")

        metadata = metadata or {}
        youtube_metadata = await self.fetch_metadata_async(youtube_url=youtube_url)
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

        if not title:
            title = youtube_metadata.get("title", "")
            if not title:
                title = f"YouTube Video: {youtube_metadata['video_id']}"

        try:
            self.validate_create(
                {
                    "title": title,
                    "youtube_url": youtube_url,
                }
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        try:
            meta = dict(metadata)
            meta.update(
                {
                    "created_at": datetime.now().isoformat(),
                    "source": "youtube",
                }
            )

            youtube_model = AssetItemYoutubeModel(
                video_id=youtube_metadata["video_id"],
                youtube_url=youtube_metadata["youtube_url"],
                channel_name=youtube_metadata.get("channel_name", ""),
                duration_ms=youtube_metadata.get("duration_ms", 0),
                thumbnail_url=youtube_metadata.get("thumbnail_url", ""),
            )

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
        except Exception as exc:
            await service.session.rollback()

            if isinstance(exc, (ValidationError, DuplicateResourceError)):
                raise
            raise ServiceError(f"Failed to create YouTube asset: {exc}") from exc

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        if "youtube_url" not in data or not data["youtube_url"]:
            raise ValueError("youtube_url is required")

        video_id = self._extract_video_id(data["youtube_url"])
        if not video_id:
            raise ValueError("Invalid YouTube URL format")

        if "duration_ms" in data and data["duration_ms"] < 0:
            raise ValueError("duration_ms must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        if "youtube_url" in data and data["youtube_url"]:
            video_id = self._extract_video_id(data["youtube_url"])
            if not video_id:
                raise ValueError("Invalid YouTube URL format")

        if "duration_ms" in data and data["duration_ms"] is not None and data["duration_ms"] < 0:
            raise ValueError("duration_ms must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        if not asset_item.youtube:
            return

        field_mapping = {
            "video_id": "video_id",
            "youtube_url": "youtube_url",
            "channel_name": "channel_name",
            "duration_ms": "duration_ms",
            "thumbnail_url": "thumbnail_url",
        }

        for field, attr in field_mapping.items():
            if field in update_data and update_data[field] is not None:
                setattr(asset_item.youtube, attr, update_data[field])

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        youtube_url = kwargs.get("youtube_url")
        video_id = kwargs.get("video_id")

        if not video_id and youtube_url:
            video_id = self._extract_video_id(youtube_url)

        if not video_id:
            return None

        if not self.api_key:
            return self._build_fallback_metadata(video_id=video_id, youtube_url=youtube_url)

        try:
            metadata = self._fetch_from_api(video_id)
            return self._build_metadata_response(
                video_id=video_id,
                youtube_url=youtube_url,
                metadata=metadata,
            )
        except Exception:
            return self._build_fallback_metadata(video_id=video_id, youtube_url=youtube_url)

    async def fetch_metadata_async(self, **kwargs) -> Optional[Dict[str, Any]]:
        youtube_url = kwargs.get("youtube_url")
        video_id = kwargs.get("video_id")

        if not video_id and youtube_url:
            video_id = self._extract_video_id(youtube_url)

        if not video_id:
            return None

        if not self.api_key:
            return self._build_fallback_metadata(video_id=video_id, youtube_url=youtube_url)

        try:
            metadata = await self._fetch_from_api_async(video_id)
            return self._build_metadata_response(
                video_id=video_id,
                youtube_url=youtube_url,
                metadata=metadata,
            )
        except Exception:
            return self._build_fallback_metadata(video_id=video_id, youtube_url=youtube_url)

    def _extract_video_id(self, url: str) -> Optional[str]:
        if not url:
            return None

        match = re.search(r"[?&]v=([a-zA-Z0-9_-]{11})", url)
        if match:
            return match.group(1)

        match = re.search(r"youtu\.be/([a-zA-Z0-9_-]{11})", url)
        if match:
            return match.group(1)

        match = re.search(r"youtube\.com/embed/([a-zA-Z0-9_-]{11})", url)
        if match:
            return match.group(1)

        return None

    def _fetch_from_api(self, video_id: str) -> Dict[str, Any]:
        if self.metadata_fetcher is not None:
            return self._normalize_video_info(self.metadata_fetcher(video_id))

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
        return self._normalize_video_info(
            {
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
        )

    async def _fetch_from_api_async(self, video_id: str) -> Dict[str, Any]:
        if self.metadata_fetcher is not None:
            return self._normalize_video_info(self.metadata_fetcher(video_id))

        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            response = await client.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={
                    "part": "snippet,contentDetails",
                    "id": video_id,
                    "key": self.api_key,
                },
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
        return self._normalize_video_info(
            {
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
        )

    def _normalize_video_info(self, video_info: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "title": video_info.get("title", ""),
            "channel_name": video_info.get(
                "channel_name",
                video_info.get("channel_title", ""),
            ),
            "duration_ms": video_info.get(
                "duration_ms",
                video_info.get("duration_seconds", 0) * 1000,
            ),
            "thumbnail_url": video_info.get("thumbnail_url", ""),
        }

    def _build_metadata_response(
        self,
        *,
        video_id: str,
        youtube_url: Optional[str],
        metadata: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "video_id": video_id,
            "youtube_url": youtube_url or f"https://www.youtube.com/watch?v={video_id}",
            "title": metadata.get("title", ""),
            "channel_name": metadata.get("channel_name", ""),
            "duration_ms": metadata.get("duration_ms", 0),
            "thumbnail_url": metadata.get(
                "thumbnail_url",
                f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
            ),
        }

    def _build_fallback_metadata(
        self,
        *,
        video_id: str,
        youtube_url: Optional[str],
    ) -> Dict[str, Any]:
        return {
            "video_id": video_id,
            "youtube_url": youtube_url or f"https://www.youtube.com/watch?v={video_id}",
            "title": "",
            "channel_name": "",
            "duration_ms": 0,
            "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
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
