from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from fastapi import UploadFile
from repom import NulByteError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, selectinload

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
)
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_source import normalize_asset_source
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.services.asset_verification_dispatcher import (
    AssetVerificationDispatcher,
)
from fast_domain.assets.services.audio_validation import validate_audio_asset_upload
from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.assets.strategies import StrategyFactory
from fast_domain.assets.strategies.audio_strategy import AudioStrategy
from fast_domain.assets.strategies.image_strategy import ImageStrategy
from fast_domain.assets.strategies.link_strategy import LinkStrategy
from fast_domain.assets.strategies.video_strategy import VideoStrategy
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import (
    DuplicateResourceError,
    FileServiceError,
    ServiceError,
    ValidationError,
)
from fast_domain.files import file_upload_service


class AssetCreateService:
    """Create generic assets through async routes and sync consumer helpers."""

    def __init__(self, session: Optional[AsyncSession] = None):
        self.session = session
        self.asset_repo = AssetItemRepository(AssetItemModel, session=session)

    async def create_asset(self, asset_type: str, **kwargs: Any):
        if self.session is None:
            raise ServiceError("Async session is required for asset creation")

        kwargs["source"] = normalize_asset_source(kwargs.get("source"))

        strategy = StrategyFactory.get_strategy(asset_type)

        try:
            asset = await strategy.create_asset(service=self, **kwargs)
            await AssetVerificationDispatcher.enqueue_after_create(asset)
            return asset
        except NulByteError:
            raise
        except (FileServiceError, ValidationError, DuplicateResourceError, ServiceError):
            raise
        except Exception as exc:
            raise_asset_service_error(
                __name__, f"Failed to create {asset_type} asset", exc
            )

    async def create_asset_detail(self, asset_type: str, **kwargs: Any) -> dict[str, Any]:
        asset = await self.create_asset(asset_type, **kwargs)
        return serialize_asset_item(asset)

    @staticmethod
    async def fetch_youtube_metadata(
        *,
        video_url: str | None = None,
        video_id: str | None = None,
    ) -> dict[str, Any]:
        """Fetch YouTube metadata without using a database session."""
        youtube_strategy = StrategyFactory.get_strategy("youtube")
        metadata = await youtube_strategy.fetch_metadata_async(
            youtube_url=video_url,
            video_id=video_id,
        )
        if not metadata:
            raise ValidationError("Failed to extract metadata from YouTube URL or video_id")
        return metadata

    @staticmethod
    async def fetch_link_metadata(*, url: str) -> dict[str, Any]:
        """Fetch link metadata without a session, returning empty metadata on any error.

        Unlike ``fetch_youtube_metadata``, this intentionally swallows
        ``ProxyRequiredError`` and other fetch errors to match link creation.
        """
        try:
            return await LinkStrategy().fetch_metadata_async(url=url) or {}
        except Exception:
            return {}

    async def get_or_create_youtube_asset(
        self,
        session: Session,
        *,
        video_url: str | None = None,
        video_id: str | None = None,
        source: str,
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        download_requested: bool | None = None,
        download_mode: YoutubeDownloadMode | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[AssetItemModel, dict[str, Any]]:
        """Get or create a YouTube asset from fetched metadata when provided.

        ``metadata`` is the fetched metadata dict returned by
        ``fetch_youtube_metadata``, not the JSON metadata supplied as
        ``meta_extra``.
        """
        source = normalize_asset_source(source)
        resolved_video_id = video_id or (
            YoutubeStrategy.extract_video_id(video_url) if video_url else None
        )
        if resolved_video_id is not None and not YoutubeStrategy.is_valid_video_id(resolved_video_id):
            raise ValidationError("Invalid YouTube video_id")

        if metadata is not None:
            metadata = self._normalize_prefetched_youtube_metadata(
                metadata,
                video_url=video_url,
                video_id=video_id,
            )
            resolved_video_id = resolved_video_id or metadata["video_id"]

        if resolved_video_id:
            identity_type, identity_key = AssetIdentityService.build_youtube_identity(
                resolved_video_id
            )
            existing = AssetIdentityService.find_existing_asset(
                session,
                identity_type=identity_type,
                identity_key=identity_key,
                type=AssetType.YOUTUBE,
            )
            if existing is not None:
                return existing, self._youtube_metadata_from_asset(existing)

        if metadata is None:
            metadata = await self.fetch_youtube_metadata(
                video_url=video_url,
                video_id=video_id,
            )

        identity_type, identity_key = AssetIdentityService.build_youtube_identity(
            metadata["video_id"]
        )
        existing = AssetIdentityService.find_existing_asset(
            session,
            identity_type=identity_type,
            identity_key=identity_key,
            type=AssetType.YOUTUBE,
        )
        if existing is not None:
            return existing, self._youtube_metadata_from_asset(existing)

        resolved_title = (title or metadata.get("title") or "").strip()
        if not resolved_title:
            resolved_title = f"YouTube Video: {metadata['video_id']}"

        asset = AssetItemModel(
            title=resolved_title,
            type=AssetType.YOUTUBE,
            identity_type=identity_type,
            identity_key=identity_key,
            meta=dict(meta_extra or {}),
            storage_path="",
            size_bytes=0,
            note=note,
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            visibility=visibility,
            source=source,
        )
        session.add(asset)
        session.flush()

        youtube_data: dict[str, Any] = {
            "asset_item_id": asset.id,
            "video_id": metadata["video_id"],
            "youtube_url": metadata["youtube_url"],
            "channel_name": metadata.get("channel_name", ""),
            "duration_ms": metadata.get("duration_ms", 0),
            "thumbnail_url": metadata.get("thumbnail_url", ""),
        }
        if download_requested is not None:
            youtube_data["download_requested"] = download_requested
        if download_mode is not None:
            youtube_data["download_mode"] = download_mode

        asset.youtube = AssetItemYoutubeModel(**youtube_data)
        session.add(asset.youtube)
        session.flush()
        return asset, metadata

    def get_or_create_youtube_asset_sync(
        self,
        session: Session,
        *,
        video_url: str | None = None,
        video_id: str | None = None,
        source: str,
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        download_requested: bool | None = None,
        download_mode: YoutubeDownloadMode | None = None,
        metadata: dict[str, Any],
    ) -> tuple[AssetItemModel, bool]:
        """Get or create a YouTube asset from already-fetched metadata."""
        source = normalize_asset_source(source)
        metadata = self._normalize_sync_youtube_metadata(
            metadata,
            video_url=video_url,
            video_id=video_id,
        )
        identity_type, identity_key = AssetIdentityService.build_youtube_identity(
            metadata["video_id"]
        )
        existing = AssetIdentityService.find_existing_asset(
            session,
            identity_type=identity_type,
            identity_key=identity_key,
            type=AssetType.YOUTUBE,
        )
        if existing is not None:
            return existing, False

        asset = self._build_youtube_asset(
            identity_type=identity_type,
            identity_key=identity_key,
            metadata=metadata,
            title=title,
            note=note,
            meta_extra=meta_extra,
            visibility=visibility,
            source=source,
            download_requested=download_requested,
            download_mode=download_mode,
        )
        session.add(asset)
        session.flush()
        return asset, True

    def get_or_create_youtube_assets(
        self,
        session: Session,
        items: Iterable[Mapping[str, Any]],
    ) -> list[tuple[AssetItemModel, bool]]:
        """Get or create YouTube assets for metadata keyword mappings.

        Each item accepts the keyword fields of
        ``get_or_create_youtube_asset_sync``. ``metadata`` and ``source`` are
        required. New assets are flushed together once before returning.
        """
        prepared_items: list[dict[str, Any]] = []
        for item in items:
            metadata = item.get("metadata")
            if not isinstance(metadata, dict):
                raise ValidationError("YouTube metadata is required")
            normalized_metadata = self._normalize_sync_youtube_metadata(
                metadata,
                video_url=item.get("video_url"),
                video_id=item.get("video_id"),
            )
            prepared_items.append(
                {
                    "metadata": normalized_metadata,
                    "source": normalize_asset_source(item.get("source")),
                    "title": item.get("title"),
                    "note": item.get("note", ""),
                    "meta_extra": item.get("meta_extra"),
                    "visibility": item.get(
                        "visibility", AssetVisibility.AUTHENTICATED
                    ),
                    "download_requested": item.get("download_requested"),
                    "download_mode": item.get("download_mode"),
                }
            )

        identities_by_video_id: dict[str, tuple[str, str]] = {}
        for item in prepared_items:
            video_id = item["metadata"]["video_id"]
            if video_id in identities_by_video_id:
                continue
            identities_by_video_id[video_id] = (
                AssetIdentityService.build_youtube_identity(video_id)
            )
        existing_by_identity = AssetIdentityService.find_existing_assets(
            session,
            identities_by_video_id.values(),
            type=AssetType.YOUTUBE,
        )
        existing_by_video_id = {
            video_id: existing_by_identity.get(identity)
            for video_id, identity in identities_by_video_id.items()
        }

        assets_by_video_id: dict[str, AssetItemModel] = {}
        outcomes: list[tuple[AssetItemModel, bool]] = []
        for item in prepared_items:
            video_id = item["metadata"]["video_id"]
            if video_id in assets_by_video_id:
                outcomes.append((assets_by_video_id[video_id], False))
                continue

            existing = existing_by_video_id[video_id]
            if existing is not None:
                assets_by_video_id[video_id] = existing
                outcomes.append((existing, False))
                continue

            identity_type, identity_key = identities_by_video_id[video_id]
            asset = self._build_youtube_asset(
                identity_type=identity_type,
                identity_key=identity_key,
                metadata=item["metadata"],
                title=item["title"],
                note=item["note"],
                meta_extra=item["meta_extra"],
                visibility=item["visibility"],
                source=item["source"],
                download_requested=item["download_requested"],
                download_mode=item["download_mode"],
            )
            session.add(asset)
            assets_by_video_id[video_id] = asset
            outcomes.append((asset, True))

        session.flush()
        return outcomes

    async def get_or_create_link_asset(
        self,
        session: Session,
        *,
        url: str,
        source: str,
        link_type: str = "news",
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[AssetItemModel, dict[str, Any]]:
        """Get or create a link asset from fetched metadata when provided.

        ``metadata`` is the fetched metadata dict returned by
        ``fetch_link_metadata``, not the JSON metadata supplied as
        ``meta_extra``.
        """
        source = normalize_asset_source(source)
        identity_type, identity_key = AssetIdentityService.build_link_identity(url)
        existing = AssetIdentityService.find_existing_asset(
            session,
            identity_type=identity_type,
            identity_key=identity_key,
            type=AssetType.LINK,
        )
        if existing is not None:
            return existing, self._link_metadata_from_asset(existing)

        if metadata is None:
            metadata = await self.fetch_link_metadata(url=url)

        parsed = urlparse(url)
        resolved_title = (title or metadata.get("title") or f"Link: {parsed.netloc}").strip()
        site_name = metadata.get("site_name", "")
        description = metadata.get("description", "")

        try:
            LinkStrategy().validate_create(
                {
                    "title": resolved_title,
                    "url": url,
                    "link_type": link_type,
                }
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        asset = AssetItemModel(
            title=resolved_title,
            type=AssetType.LINK,
            identity_type=identity_type,
            identity_key=identity_key,
            meta=dict(meta_extra or {}),
            storage_path="",
            size_bytes=0,
            note=note,
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            visibility=visibility,
            source=source,
        )
        session.add(asset)
        session.flush()

        asset.link = AssetItemLinkModel(
            asset_item_id=asset.id,
            url=url,
            link_type=link_type,
            site_name=site_name,
            description=description,
        )
        session.add(asset.link)
        session.flush()
        return asset, metadata

    @staticmethod
    def _normalize_prefetched_youtube_metadata(
        metadata: dict[str, Any],
        *,
        video_url: str | None,
        video_id: str | None,
    ) -> dict[str, Any]:
        normalized_metadata = dict(metadata)
        metadata_video_id = normalized_metadata.get("video_id")
        if not isinstance(metadata_video_id, str) or not YoutubeStrategy.is_valid_video_id(
            metadata_video_id
        ):
            raise ValidationError("YouTube metadata must include a valid video_id")

        requested_video_ids = [video_id]
        if video_url:
            requested_video_ids.append(YoutubeStrategy.extract_video_id(video_url))
        if any(
            requested_video_id is not None and requested_video_id != metadata_video_id
            for requested_video_id in requested_video_ids
        ):
            raise ValidationError("YouTube metadata video_id does not match the requested video")

        normalized_metadata["youtube_url"] = YoutubeStrategy.canonical_youtube_url(
            metadata_video_id
        )
        return normalized_metadata

    @staticmethod
    def _normalize_sync_youtube_metadata(
        metadata: dict[str, Any] | None,
        *,
        video_url: str | None,
        video_id: str | None,
    ) -> dict[str, Any]:
        if not isinstance(metadata, dict):
            raise ValidationError("YouTube metadata is required")
        return AssetCreateService._normalize_prefetched_youtube_metadata(
            metadata,
            video_url=video_url,
            video_id=video_id,
        )

    @staticmethod
    def _build_youtube_asset(
        *,
        identity_type: str,
        identity_key: str,
        metadata: dict[str, Any],
        title: str | None,
        note: str,
        meta_extra: dict[str, Any] | None,
        visibility: AssetVisibility,
        source: str,
        download_requested: bool | None,
        download_mode: YoutubeDownloadMode | None,
    ) -> AssetItemModel:
        video_id = metadata["video_id"]
        resolved_title = (title or metadata.get("title") or "").strip()
        if not resolved_title:
            resolved_title = f"YouTube Video: {video_id}"

        asset = AssetItemModel(
            title=resolved_title,
            type=AssetType.YOUTUBE,
            identity_type=identity_type,
            identity_key=identity_key,
            meta=dict(meta_extra or {}),
            storage_path="",
            size_bytes=0,
            note=note,
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            visibility=visibility,
            source=source,
        )
        youtube_data: dict[str, Any] = {
            "video_id": video_id,
            "youtube_url": metadata["youtube_url"],
            "channel_name": metadata.get("channel_name", ""),
            "duration_ms": metadata.get("duration_ms", 0),
            "thumbnail_url": metadata.get("thumbnail_url", ""),
        }
        if download_requested is not None:
            youtube_data["download_requested"] = download_requested
        if download_mode is not None:
            youtube_data["download_mode"] = download_mode
        asset.youtube = AssetItemYoutubeModel(**youtube_data)
        return asset

    async def get_or_create_uploaded_image_asset(
        self,
        session: Session,
        *,
        file: UploadFile,
        upload_group: str | None,
        source: str,
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        width: int = 0,
        height: int = 0,
    ) -> AssetItemModel:
        source = normalize_asset_source(source)
        strategy = ImageStrategy()
        return await self._get_or_create_uploaded_file_asset(
            session,
            file=file,
            upload_group=upload_group,
            source=source,
            title=title,
            note=note,
            meta_extra=meta_extra,
            visibility=visibility,
            asset_type=AssetType.IMAGE,
            asset_label="Image",
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            strategy=strategy,
            type_data={"width": width, "height": height},
        )

    async def get_or_create_uploaded_video_asset(
        self,
        session: Session,
        *,
        file: UploadFile,
        upload_group: str | None,
        source: str,
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        width: int = 0,
        height: int = 0,
        fps: int = 0,
        duration_ms: int = 0,
        codec: str = "",
    ) -> AssetItemModel:
        source = normalize_asset_source(source)
        strategy = VideoStrategy()
        return await self._get_or_create_uploaded_file_asset(
            session,
            file=file,
            upload_group=upload_group,
            source=source,
            title=title,
            note=note,
            meta_extra=meta_extra,
            visibility=visibility,
            asset_type=AssetType.VIDEO,
            asset_label="Video",
            verification_status=AssetVerificationStatus.PENDING,
            strategy=strategy,
            type_data={
                "width": width,
                "height": height,
                "fps": fps,
                "duration_ms": duration_ms,
                "codec": codec,
            },
        )

    async def create_file_backed_asset(
        self,
        *,
        strategy: Any,
        asset_type: AssetType,
        asset_label: str,
        verification_status: AssetVerificationStatus,
        file: UploadFile,
        group: str | None,
        title: str | None,
        note: str,
        metadata: dict[str, Any] | None,
        type_data: dict[str, Any],
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        source: str | None = None,
    ) -> AssetItemModel:
        from fast_domain.files import file_upload_service

        if self.session is None:
            raise ServiceError("Async session is required for asset creation")
        if not file:
            raise ValidationError(f"file is required for {asset_type.value} asset")
        source = normalize_asset_source(source)
        allowed_extensions = None
        allowed_mime_types = None
        upload_validator = None
        if asset_type == AssetType.IMAGE:
            allowed_extensions = fast_domain_config.assets.image_allowed_extensions
        elif asset_type == AssetType.AUDIO:
            upload_validator = validate_audio_asset_upload

        staged = await file_upload_service.stage_upload(
            file,
            upload_kind="asset",
            group=group,
            allowed_extensions=allowed_extensions,
            allowed_mime_types=allowed_mime_types,
            upload_validator=upload_validator,
        )
        file_path = None
        try:
            resolved_title, _, _, prepared_data = await self._prepare_file_backed_asset_payload(
                strategy=strategy,
                file=staged,
                title=title,
                asset_label=asset_label,
                type_data=type_data,
            )
            identity_type, identity_key = AssetIdentityService.build_file_identity_from_staged_upload(
                staged
            )
            await AssetIdentityService.ensure_unique_identity(
                self.asset_repo,
                identity_type,
                identity_key,
            )
            file_info = await file_upload_service.commit_staged_upload(
                staged,
                upload_kind="asset",
                group=group,
            )
            file_path = file_info["file_path"]

            asset_item, detail_model = self._build_file_backed_asset_models(
                strategy=strategy,
                asset_type=asset_type,
                identity_type=identity_type,
                identity_key=identity_key,
                title=resolved_title,
                note=note,
                metadata=metadata,
                verification_status=verification_status,
                visibility=visibility,
                source=source,
                prepared_data=prepared_data,
                file_info=file_info,
            )
            return await strategy._persist_asset_with_detail(
                service=self,
                asset_item=asset_item,
                detail_model=detail_model,
            )
        except Exception as exc:
            await strategy._rollback_with_optional_cleanup(
                service=self,
                exc=exc,
                message=f"Failed to create {asset_type.value} asset",
                cleanup=((lambda: file_upload_service.delete_file(file_path)) if file_path else None),
            )
        finally:
            await file_upload_service.discard_staged_upload(staged)

    def create_audio_asset_from_bytes(
        self,
        session: Session,
        *,
        content: bytes,
        filename: str,
        content_type: str | None,
        source: str,
        group: str | None = None,
        title: str | None = None,
        note: str = "",
        metadata: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        dispatcher: Callable[[AssetItemModel], Any] | None = None,
    ) -> AssetItemModel:
        """Create a pending audio asset from validated bytes without committing."""
        if not content:
            raise ValidationError("content is required")
        if not filename or not filename.strip():
            raise ValidationError("filename is required")

        clean_filename = filename.strip()
        source = normalize_asset_source(source)
        validate_audio_asset_upload(
            filename=clean_filename,
            content_type=content_type,
            data=content,
        )
        identity_type, identity_key = AssetIdentityService.build_file_identity_from_bytes(
            content
        )
        AssetIdentityService.ensure_unique_identity_in_session(
            session,
            AssetItemModel,
            identity_type,
            identity_key,
        )

        resolved_title = (title or "").strip() or Path(clean_filename).stem.strip()
        if not resolved_title:
            resolved_title = "Uploaded Audio"
        resolved_duration_ms = 0 if duration_ms is None else duration_ms
        try:
            AudioStrategy().validate_create(
                {"title": resolved_title, "duration_ms": resolved_duration_ms}
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        normalized_group = fast_domain_config.files.normalize_group(group)
        upload_root = file_upload_service.get_base_upload_dir()
        storage_path, size_bytes = save_or_overwrite_asset_file(
            existing_path=None,
            upload_root=upload_root,
            group=normalized_group,
            filename=clean_filename,
            content=content,
        )
        asset = AssetItemModel(
            title=resolved_title,
            type=AssetType.AUDIO,
            identity_type=identity_type,
            identity_key=identity_key,
            meta=dict(metadata or {}),
            storage_path=storage_path,
            size_bytes=size_bytes,
            note=note,
            verification_status=AssetVerificationStatus.PENDING,
            visibility=visibility,
            source=source,
        )
        asset.audio = AssetItemAudioModel(duration_ms=resolved_duration_ms)
        try:
            # A SAVEPOINT keeps the caller's transaction usable when the flush
            # fails (for example an identity race); only this asset is undone.
            with session.begin_nested():
                session.add(asset)
                session.flush()
        except Exception:
            file_upload_service.delete_file(storage_path)
            raise

        if dispatcher is not None:
            dispatcher(asset)
        return asset

    @staticmethod
    async def _get_or_create_uploaded_file_asset(
        session: Session,
        *,
        file: UploadFile,
        upload_group: str | None,
        source: str,
        title: str | None,
        note: str,
        meta_extra: dict[str, Any] | None,
        visibility: AssetVisibility,
        asset_type: AssetType,
        asset_label: str,
        verification_status: AssetVerificationStatus,
        strategy: Any,
        type_data: dict[str, Any],
    ) -> AssetItemModel:
        if not file:
            raise ValidationError(f"file is required for {asset_type.value} asset")
        source = normalize_asset_source(source)
        allowed_extensions = (
            fast_domain_config.assets.image_allowed_extensions
            if asset_type == AssetType.IMAGE
            else None
        )

        staged = await file_upload_service.stage_upload(
            file,
            upload_kind="asset",
            group=upload_group,
            allowed_extensions=allowed_extensions,
        )
        file_path = None
        try:
            identity_type, identity_key = AssetIdentityService.build_file_identity_from_staged_upload(
                staged
            )
            existing = AssetCreateService._find_existing_uploaded_asset(
                session,
                asset_type=asset_type,
                identity_type=identity_type,
                identity_key=identity_key,
            )
            if existing is not None:
                if getattr(existing, "deleted_at", None) is not None:
                    raise DuplicateResourceError(
                        f"Asset identity already exists: {identity_type}={identity_key}"
                    )
                return existing

            resolved_title, _, _, prepared_data = await AssetCreateService._prepare_file_backed_asset_payload(
                strategy=strategy,
                file=staged,
                title=title,
                asset_label=asset_label,
                type_data=type_data,
            )
            file_info = await file_upload_service.commit_staged_upload(
                staged,
                upload_kind="asset",
                group=upload_group,
            )
            file_path = file_info["file_path"]
            asset, detail_model = AssetCreateService._build_file_backed_asset_models(
                strategy=strategy,
                asset_type=asset_type,
                identity_type=identity_type,
                identity_key=identity_key,
                title=resolved_title,
                note=note,
                metadata=meta_extra,
                verification_status=verification_status,
                visibility=visibility,
                source=source,
                prepared_data=prepared_data,
                file_info=file_info,
            )
            session.add(asset)
            session.flush()
            detail_model.asset_item_id = asset.id
            setattr(asset, asset_type.value, detail_model)
            session.add(detail_model)
            session.flush()
            return asset
        except Exception as exc:
            if file_path is not None:
                try:
                    file_upload_service.delete_file(file_path)
                except Exception:
                    pass
            if isinstance(
                exc, (FileServiceError, ValidationError, DuplicateResourceError)
            ):
                raise
            raise_asset_service_error(
                __name__, f"Failed to create {asset_type.value} asset", exc
            )
        finally:
            await file_upload_service.discard_staged_upload(staged)

    @staticmethod
    def _find_existing_uploaded_asset(
        session: Session,
        *,
        asset_type: AssetType,
        identity_type: str,
        identity_key: str,
    ) -> AssetItemModel | None:
        load_options = []
        if asset_type == AssetType.IMAGE:
            load_options.append(selectinload(AssetItemModel.image))
        elif asset_type == AssetType.VIDEO:
            load_options.append(selectinload(AssetItemModel.video))

        stmt = select(AssetItemModel)
        if load_options:
            stmt = stmt.options(*load_options)
        stmt = stmt.where(
            AssetItemModel.identity_type == identity_type,
            AssetItemModel.identity_key == identity_key,
            AssetItemModel.type == asset_type,
        )
        return session.execute(stmt).scalars().first()

    @staticmethod
    async def _prepare_file_backed_asset_payload(
        *,
        strategy: Any,
        file: Any,
        title: str | None,
        asset_label: str,
        type_data: dict[str, Any],
    ) -> tuple[str, str, str, dict[str, Any]]:
        resolved_title = AssetTitleService.resolve_upload_title(
            provided_title=title,
            file=file,
            asset_label=asset_label,
        )
        identity_type, identity_key = AssetIdentityService.build_file_identity_from_staged_upload(file)
        prepared_data = await strategy.prepare_file_backed_create_data(
            title=resolved_title,
            file=file,
            type_data=dict(type_data),
        )
        try:
            strategy.validate_create(prepared_data)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return resolved_title, identity_type, identity_key, prepared_data

    @staticmethod
    def _build_file_backed_asset_models(
        *,
        strategy: Any,
        asset_type: AssetType,
        identity_type: str,
        identity_key: str,
        title: str,
        note: str,
        metadata: dict[str, Any] | None,
        verification_status: AssetVerificationStatus,
        visibility: AssetVisibility,
        source: str,
        prepared_data: dict[str, Any],
        file_info: dict[str, Any],
    ) -> tuple[AssetItemModel, Any]:
        finalized_data = strategy.finalize_file_backed_create_data(
            prepared_data,
            file_info=file_info,
        )
        detail_model = strategy.build_detail_model(finalized_data)
        asset = AssetItemModel(
            title=title,
            type=asset_type,
            identity_type=identity_type,
            identity_key=identity_key,
            meta=dict(metadata or {}),
            storage_path=file_info["relative_path"],
            size_bytes=file_info["file_size"],
            note=note,
            verification_status=verification_status,
            visibility=visibility,
            source=source,
        )
        return asset, detail_model

    @staticmethod
    def _youtube_metadata_from_asset(asset: AssetItemModel) -> dict[str, Any]:
        metadata: dict[str, Any] = {"title": asset.title}
        if asset.youtube:
            metadata.update(
                {
                    "video_id": asset.youtube.video_id,
                    "youtube_url": asset.youtube.youtube_url,
                    "channel_name": asset.youtube.channel_name,
                    "duration_ms": asset.youtube.duration_ms,
                    "thumbnail_url": asset.youtube.thumbnail_url,
                }
            )
        return metadata

    @staticmethod
    def _link_metadata_from_asset(asset: AssetItemModel) -> dict[str, Any]:
        metadata: dict[str, Any] = {"title": asset.title}
        if asset.link:
            metadata.update(
                {
                    "site_name": asset.link.site_name,
                    "description": asset.link.description,
                }
            )
        return metadata
