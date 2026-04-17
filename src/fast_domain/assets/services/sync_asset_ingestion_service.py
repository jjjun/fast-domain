from __future__ import annotations

import asyncio
import inspect
import mimetypes
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from PIL import Image
from requests import Response
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.strategies.image_strategy import ImageStrategy
from fast_domain.files import file_upload_service
from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError


class SyncAssetIngestionService:
    """Sync create-or-link entry point for task/worker image ingestion."""

    def __init__(
        self,
        session: Session,
        *,
        asset_repo: SyncAssetItemRepository | None = None,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        max_download_size_bytes: int | None = None,
        max_redirects: int = 3,
        request_session: requests.Session | None = None,
        image_strategy: ImageStrategy | None = None,
    ):
        self.session = session
        self.asset_repo = asset_repo or SyncAssetItemRepository(AssetItemModel, session=session)
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.max_download_size_bytes = (
            max_download_size_bytes
            if max_download_size_bytes is not None
            else int(file_upload_service.settings.max_file_size)
        )
        self.max_redirects = max_redirects
        self.request_session = request_session or requests.Session()
        self.image_strategy = image_strategy or ImageStrategy()

    def create_or_link_image_from_bytes(
        self,
        *,
        content: bytes,
        filename: str,
        group: str | None = None,
        title: str | None = None,
        note: str = "",
        metadata: dict[str, Any] | None = None,
        width: int = 0,
        height: int = 0,
        content_type: str | None = None,
        source: str = "",
    ) -> AssetItemModel:
        if not content:
            raise ValidationError("content is required")
        if not filename or not filename.strip():
            raise ValidationError("filename is required")

        clean_filename = filename.strip()
        resolved_content_type = content_type or mimetypes.guess_type(clean_filename)[0]
        self._validate_image_file_metadata(
            filename=clean_filename,
            content_type=resolved_content_type,
        )
        identity_type, identity_key = AssetIdentityService.build_file_identity_from_bytes(content)
        existing = self._get_existing_asset_by_identity(
            identity_type=identity_type,
            identity_key=identity_key,
        )
        if existing is not None:
            return existing

        prepared = self._prepare_image_create_data(
            content=content,
            filename=clean_filename,
            title=title,
            width=width,
            height=height,
            content_type=resolved_content_type,
            identity_type=identity_type,
            identity_key=identity_key,
        )

        return self._persist_new_image_asset(
            content=content,
            group=group,
            note=note,
            metadata=metadata,
            prepared=prepared,
            source=source,
        )

    def create_or_link_image_from_url(
        self,
        *,
        url: str,
        group: str | None = None,
        title: str | None = None,
        note: str = "",
        metadata: dict[str, Any] | None = None,
        width: int = 0,
        height: int = 0,
        source: str = "",
    ) -> AssetItemModel:
        content, filename, content_type = self._download_image_bytes(url)
        merged_metadata = dict(metadata or {})
        merged_metadata.setdefault("source_url", url)
        return self.create_or_link_image_from_bytes(
            content=content,
            filename=filename,
            group=group,
            title=title,
            note=note,
            metadata=merged_metadata,
            width=width,
            height=height,
            content_type=content_type,
            source=source,
        )

    def _download_image_bytes(self, url: str) -> tuple[bytes, str, str]:
        parsed = urlparse((url or "").strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValidationError("url must be a valid http/https URL")

        last_error: Exception | None = None
        for _ in range(self.max_retries + 1):
            try:
                response = self.request_session.get(
                    url,
                    timeout=self.timeout_seconds,
                    allow_redirects=True,
                    stream=True,
                )
                response.raise_for_status()
                return self._read_image_bytes_from_response(response, url=url)
            except (requests.RequestException, ValidationError) as exc:
                last_error = exc
                if isinstance(exc, ValidationError):
                    break
        raise ServiceError(f"Failed to download image from URL: {last_error}") from last_error

    def _prepare_image_create_data(
        self,
        *,
        content: bytes,
        filename: str,
        title: str | None,
        width: int,
        height: int,
        content_type: str | None,
        identity_type: str,
        identity_key: str,
    ) -> dict[str, Any]:
        resolved_width, resolved_height = self._resolve_image_dimensions(
            content=content,
            width=width,
            height=height,
        )
        clean_filename = filename.strip()
        resolved_content_type = content_type or mimetypes.guess_type(clean_filename)[0]
        resolved_title = title.strip() if title and title.strip() else Path(clean_filename).stem.strip()
        if not resolved_title:
            upload_file = type("UploadLike", (), {"filename": clean_filename})()
            resolved_title = AssetTitleService.resolve_upload_title(
                provided_title=title,
                file=upload_file,
                asset_label="Image",
            )

        prepared = {
            "title": resolved_title,
            "width": resolved_width,
            "height": resolved_height,
            "filename": clean_filename,
            "content_type": resolved_content_type,
            "identity_type": identity_type,
            "identity_key": identity_key,
        }
        self.image_strategy.validate_create(prepared)
        return prepared

    def _get_existing_asset_by_identity(
        self,
        *,
        identity_type: str,
        identity_key: str,
    ) -> AssetItemModel | None:
        existing = self.asset_repo.get_by_identity(
            identity_type=identity_type,
            identity_key=identity_key,
            include_deleted=True,
        )
        if existing is None:
            return None
        if getattr(existing, "is_deleted", False):
            raise DuplicateResourceError(
                f"Asset identity already exists in deleted state: {identity_type}={identity_key}"
            )
        return existing

    def _persist_new_image_asset(
        self,
        *,
        content: bytes,
        group: str | None,
        note: str,
        metadata: dict[str, Any] | None,
        prepared: dict[str, Any],
        source: str = "",
    ) -> AssetItemModel:
        file_info = None
        try:
            file_info = self._run_upload_file(
                content,
                upload_kind="asset",
                group=group,
                filename=prepared["filename"],
                content_type=prepared["content_type"],
            )
            asset = AssetItemModel(
                title=prepared["title"],
                type=AssetType.IMAGE,
                identity_type=prepared["identity_type"],
                identity_key=prepared["identity_key"],
                meta=dict(metadata or {}),
                storage_path=file_info["relative_path"],
                size_bytes=file_info["file_size"],
                note=note,
                verification_status=AssetVerificationStatus.NOT_REQUIRED,
                source=source,
            )
            image_detail = self.image_strategy.build_detail_model(prepared)
            return self._persist_asset_with_detail(asset=asset, detail=image_detail)
        except Exception as exc:
            self.session.rollback()
            if file_info is not None:
                try:
                    file_upload_service.delete_file(file_info["file_path"])
                except Exception:
                    pass
            if isinstance(exc, (ValidationError, DuplicateResourceError, ServiceError)):
                raise
            raise ServiceError(f"Failed to ingest image asset: {exc}") from exc

    def _read_image_bytes_from_response(self, response: Response, *, url: str) -> tuple[bytes, str, str]:
        if len(getattr(response, "history", [])) > self.max_redirects:
            raise ValidationError("too many redirects while downloading image")

        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        filename = self._resolve_filename_from_response(url=url, content_type=content_type)
        self._validate_image_file_metadata(filename=filename, content_type=content_type)

        chunks: list[bytes] = []
        total_size = 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total_size += len(chunk)
            if total_size > self.max_download_size_bytes:
                raise ValidationError("downloaded image exceeds max size")
            chunks.append(chunk)

        content = b"".join(chunks)
        if not content:
            raise ValidationError("downloaded image is empty")
        return content, filename, content_type

    def _resolve_filename_from_response(self, *, url: str, content_type: str) -> str:
        parsed = urlparse(url)
        candidate = Path(parsed.path).name.strip()
        if candidate and Path(candidate).suffix.lower() in file_upload_service.settings.allowed_extensions:
            return candidate

        guessed_ext = mimetypes.guess_extension(content_type or "") or ".bin"
        return f"downloaded_image{guessed_ext}"

    def _validate_image_file_metadata(self, *, filename: str, content_type: str | None) -> None:
        extension = Path(filename).suffix.lower()
        if extension not in file_upload_service.settings.allowed_extensions:
            raise ValidationError(f"unsupported file extension for image ingestion: {extension}")
        if content_type and not content_type.startswith("image/"):
            raise ValidationError(f"content-type must be image/*, got {content_type}")

    def _resolve_image_dimensions(self, *, content: bytes, width: int, height: int) -> tuple[int, int]:
        if width > 0 and height > 0:
            return width, height
        try:
            image = Image.open(BytesIO(content))
            detected_width, detected_height = image.size
        except Exception as exc:
            raise ValidationError(f"Failed to detect image dimensions: {exc}") from exc
        return (
            width if width > 0 else detected_width,
            height if height > 0 else detected_height,
        )

    def _persist_asset_with_detail(
        self,
        *,
        asset: AssetItemModel,
        detail: AssetItemImageModel,
    ) -> AssetItemModel:
        self.session.add(asset)
        self.session.flush()
        detail.asset_item_id = asset.id
        asset.image = detail
        self.session.add(detail)
        self.session.flush()
        self.session.expunge(detail)
        self.session.expunge(asset)
        self.session.commit()
        return asset

    @staticmethod
    def _run_upload_file(content: bytes, **kwargs: Any) -> dict[str, Any]:
        result = file_upload_service.upload_file(content, **kwargs)
        if not inspect.isawaitable(result):
            return result

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(result)

        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                lambda: asyncio.run(result)
            )
            return future.result()
