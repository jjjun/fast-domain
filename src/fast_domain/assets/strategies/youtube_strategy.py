"""YouTube asset type strategy with YouTube Data API v3 integration."""

import asyncio
import re
from datetime import timedelta
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlsplit

import httpx

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
)
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import build_guarded_async_httpx_client
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.egress.url_guard import (
    validate_external_fetch_url,
    validate_external_redirect_url,
)
from fast_domain.exceptions import DuplicateResourceError, ValidationError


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
        # services/__init__ imports asset_create_service, which imports strategy classes.
        from fast_domain.assets.services.asset_identity_service import (
            AssetIdentityService,
        )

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
            meta = self._stamp_meta(metadata, source="youtube")

            youtube_model = AssetItemYoutubeModel(
                video_id=youtube_metadata["video_id"],
                youtube_url=youtube_metadata["youtube_url"],
                channel_name=youtube_metadata.get("channel_name", ""),
                duration_ms=youtube_metadata.get("duration_ms", 0),
                thumbnail_url=youtube_metadata.get("thumbnail_url", ""),
                download_requested=bool(type_specific_params.get("download_requested", False)),
                download_mode=type_specific_params.get(
                    "download_mode",
                    YoutubeDownloadMode.NORMAL,
                ),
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
                visibility=type_specific_params.get("visibility", AssetVisibility.AUTHENTICATED),
                source=type_specific_params.get("source", ""),
            )

            return await self._persist_asset_with_detail(
                service=service,
                asset_item=asset_item,
                detail_model=youtube_model,
            )
        except Exception as exc:
            await service.session.rollback()

            if isinstance(exc, (ValidationError, DuplicateResourceError)):
                raise
            raise_asset_service_error(__name__, "Failed to create YouTube asset", exc)

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        if "youtube_url" not in data or not data["youtube_url"]:
            raise ValueError("youtube_url is required")

        video_id = self.extract_video_id(data["youtube_url"])
        if not video_id:
            raise ValueError("Invalid YouTube URL format")

        if "duration_ms" in data and data["duration_ms"] < 0:
            raise ValueError("duration_ms must be non-negative")

    async def fetch_metadata_async(self, **kwargs) -> Optional[Dict[str, Any]]:
        youtube_url = kwargs.get("youtube_url")
        video_id = kwargs.get("video_id")

        if not video_id and youtube_url:
            video_id = self.extract_video_id(youtube_url)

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
        except ProxyRequiredError:
            raise
        except Exception:
            return self._build_fallback_metadata(video_id=video_id, youtube_url=youtube_url)

    @staticmethod
    def extract_video_id(url: str) -> Optional[str]:
        if not url:
            return None

        parts = urlsplit(url.strip())
        host = parts.netloc.lower()
        path = parts.path.rstrip("/")

        if host == "youtu.be":
            video_id = path.lstrip("/").split("/", 1)[0]
            return video_id if YoutubeStrategy.is_valid_video_id(video_id) else None

        if host == "youtube.com" or host.endswith(".youtube.com"):
            if path == "/watch":
                video_id = (parse_qs(parts.query).get("v") or [""])[0]
                return video_id if YoutubeStrategy.is_valid_video_id(video_id) else None

            match = re.fullmatch(r"/embed/([a-zA-Z0-9_-]{11})", path)
            if match:
                return match.group(1)

            match = re.fullmatch(r"/v/([a-zA-Z0-9_-]{11})", path)
            if match:
                return match.group(1)

        return None

    @staticmethod
    def is_valid_video_id(video_id: str) -> bool:
        return bool(re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id or ""))

    @staticmethod
    def canonical_youtube_url(video_id: str) -> str:
        return f"https://www.youtube.com/watch?v={video_id}"

    async def _fetch_from_api_async(self, video_id: str) -> Dict[str, Any]:
        if self.metadata_fetcher is not None:
            return self._normalize_video_info(self.metadata_fetcher(video_id))

        deadline = ExternalFetchDeadline(
            fast_domain_config.assets.external_fetch_deadline_seconds
        )
        try:
            async with asyncio.timeout_at(deadline.expires_at):
                return await self._fetch_from_api_with_deadline(video_id, deadline)
        except TimeoutError as exc:
            raise httpx.TimeoutException(
                f"YouTube metadata fetch exceeded its {deadline.timeout_seconds:g} second deadline"
            ) from exc

    async def _fetch_from_api_with_deadline(
        self,
        video_id: str,
        deadline: ExternalFetchDeadline,
    ) -> Dict[str, Any]:
        cfg = fast_domain_config.assets
        deadline.check()
        current_url = validate_external_fetch_url(
            "https://www.googleapis.com/youtube/v3/videos",
            allowed_hosts=cfg.external_fetch_allowed_hosts,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        )
        params = {
            "part": "snippet,contentDetails",
            "id": video_id,
            "key": self.api_key,
        }
        async with build_guarded_async_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(10),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            for _ in range(cfg.external_fetch_max_redirects + 1):
                deadline.check()
                response = await client.get(current_url, params=params)
                deadline.check()
                params = None
                if 300 <= response.status_code < 400:
                    current_url = validate_external_redirect_url(
                        base_url=current_url,
                        location=response.headers.get("location") or "",
                        allowed_hosts=cfg.external_fetch_allowed_hosts,
                        allow_private_networks=cfg.external_fetch_allow_private_networks,
                    )
                    continue
                response.raise_for_status()
                break
            else:
                raise ValueError("Too many redirects while fetching YouTube metadata")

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
            "youtube_url": self.canonical_youtube_url(video_id),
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
            "youtube_url": self.canonical_youtube_url(video_id),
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
