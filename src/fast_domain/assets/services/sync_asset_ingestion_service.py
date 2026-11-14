from __future__ import annotations

import asyncio
import logging
import mimetypes
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlsplit

import httpx
import requests
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_source import normalize_asset_source
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.services.image_validation import (
    canonical_image_file_metadata,
    validate_image_bytes,
)
from fast_domain.assets.strategies.image_strategy import ImageStrategy
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import build_guarded_httpx_client
from fast_domain.egress.url_guard import (
    validate_external_fetch_url,
    validate_external_redirect_url,
)
from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError
from fast_domain.files import file_upload_service
from fast_domain.redaction import redact_sensitive_text

logger = logging.getLogger(__name__)


@dataclass
class _DownloadedResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes
    history: list[Any]
    raise_for_status: Any


def _describe_download_failure(exc: Exception, url: str) -> str:
    """Summarize a failed download without the URL userinfo or query string.

    httpx and requests put the full request URL into their error text (requests connection
    errors include the path and query), so transport errors are described by exception type,
    status code, and host only. ValidationError messages come from this module and the URL
    guard and carry at most a host name, so their reason is kept.
    """
    parts = [type(exc).__name__]
    status_code = getattr(getattr(exc, "response", None), "status_code", None)
    if status_code is not None:
        parts.append(f"status={status_code}")
    host = urlsplit(url).hostname
    if host:
        parts.append(f"host={host}")
    if isinstance(exc, ValidationError):
        parts.append(f"reason={redact_sensitive_text(str(exc))}")
    return " ".join(parts)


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
        request_session: Any | None = None,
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
        self.request_session = request_session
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
        source: str | None = None,
    ) -> AssetItemModel:
        if not content:
            raise ValidationError("content is required")
        if not filename or not filename.strip():
            raise ValidationError("filename is required")
        source = normalize_asset_source(source)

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
        source: str | None = None,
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
        cfg = fast_domain_config.assets
        deadline = ExternalFetchDeadline(cfg.external_fetch_deadline_seconds)
        try:
            deadline.check()
            current_url = validate_external_fetch_url(
                url,
                allowed_hosts=cfg.external_fetch_allowed_hosts,
                allow_private_networks=cfg.external_fetch_allow_private_networks,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        last_error: Exception | None = None
        for _ in range(self.max_retries + 1):
            try:
                deadline.check()
                response = self._get_with_redirect_guard(current_url, deadline=deadline)
                response.raise_for_status()
                return self._read_image_bytes_from_response(response, url=current_url)
            except (httpx.HTTPError, requests.RequestException, ValidationError) as exc:
                last_error = exc
                if isinstance(exc, ValidationError):
                    break
                if isinstance(exc, httpx.TimeoutException):
                    break
        if last_error is not None:
            logger.error(
                "Failed to download image from URL: %s",
                _describe_download_failure(last_error, current_url),
            )
            raise ServiceError("Failed to download image from URL") from last_error
        raise ServiceError("Failed to download image from URL")

    def _get_with_redirect_guard(
        self,
        url: str,
        *,
        deadline: ExternalFetchDeadline | None = None,
    ) -> "_DownloadedResponse":
        cfg = fast_domain_config.assets
        deadline = deadline or ExternalFetchDeadline(cfg.external_fetch_deadline_seconds)
        deadline.check()
        if self.request_session is not None:
            return self._get_with_redirect_guard_client(
                self.request_session,
                url,
                deadline=deadline,
            )

        with build_guarded_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(self.timeout_seconds),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            return self._get_with_redirect_guard_client(
                client,
                url,
                deadline=deadline,
            )

    def _get_with_redirect_guard_client(
        self,
        client: Any,
        url: str,
        *,
        deadline: ExternalFetchDeadline,
    ) -> "_DownloadedResponse":
        cfg = fast_domain_config.assets
        current_url = url
        for _ in range(min(self.max_redirects, cfg.external_fetch_max_redirects) + 1):
            deadline.check()
            response = self._get_one_response(client, current_url, deadline=deadline)
            deadline.check()
            if 300 <= response.status_code < 400:
                try:
                    current_url = validate_external_redirect_url(
                        base_url=current_url,
                        location=response.headers.get("location") or "",
                        allowed_hosts=cfg.external_fetch_allowed_hosts,
                        allow_private_networks=cfg.external_fetch_allow_private_networks,
                    )
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                continue
            return response
        raise ValidationError("too many redirects while downloading image")

    def _get_one_response(
        self,
        client: Any,
        url: str,
        *,
        deadline: ExternalFetchDeadline,
    ) -> Any:
        stream = getattr(client, "stream", None)
        if callable(stream):
            stream_context = stream("GET", url, follow_redirects=False)
            if hasattr(stream_context, "__enter__"):
                with stream_context as response:
                    if 300 <= response.status_code < 400:
                        return response
                    return self._download_response_body(
                        response,
                        url=url,
                        deadline=deadline,
                    )
        response = client.get(
            url,
            timeout=deadline.requests_timeout(self.timeout_seconds),
            allow_redirects=False,
            stream=True,
        )
        if 300 <= response.status_code < 400:
            return response
        return self._download_response_body(response, url=url, deadline=deadline)

    def _download_response_body(
        self,
        response: Any,
        *,
        url: str,
        deadline: ExternalFetchDeadline,
    ) -> "_DownloadedResponse":
        chunks: list[bytes] = []
        total_size = 0
        for chunk in self._iter_response_bytes(response):
            deadline.check()
            if not chunk:
                continue
            total_size += len(chunk)
            if total_size > self.max_download_size_bytes:
                raise ValidationError("downloaded image exceeds max size")
            chunks.append(chunk)
        deadline.check()

        return _DownloadedResponse(
            status_code=response.status_code,
            headers=dict(response.headers),
            content=b"".join(chunks),
            history=list(getattr(response, "history", [])),
            raise_for_status=response.raise_for_status,
        )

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
        if getattr(existing, "deleted_at", None) is not None:
            AssetIdentityService.ensure_unique_identity_in_session(
                self.session,
                AssetItemModel,
                identity_type,
                identity_key,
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
        source: str,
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
            raise_asset_service_error(__name__, "Failed to ingest image asset", exc)

    def _read_image_bytes_from_response(self, response: Any, *, url: str) -> tuple[bytes, str, str]:
        if len(getattr(response, "history", [])) > self.max_redirects:
            raise ValidationError("too many redirects while downloading image")

        response_content_type = (
            response.headers.get("Content-Type") or ""
        ).split(";")[0].strip().lower()
        self._validate_image_response_content_type(response_content_type)

        content = getattr(response, "content", b"")
        if content and len(content) > self.max_download_size_bytes:
            raise ValidationError("downloaded image exceeds max size")
        if not content:
            chunks: list[bytes] = []
            total_size = 0
            for chunk in self._iter_response_bytes(response):
                if chunk:
                    total_size += len(chunk)
                    if total_size > self.max_download_size_bytes:
                        raise ValidationError("downloaded image exceeds max size")
                    chunks.append(chunk)
            content = b"".join(chunks)
        if not content:
            raise ValidationError("downloaded image is empty")

        image_format, _ = validate_image_bytes(content)
        canonical_ext, content_type = canonical_image_file_metadata(image_format)
        filename = self._resolve_filename_from_response(url=url, canonical_ext=canonical_ext)
        self._validate_image_file_metadata(filename=filename, content_type=content_type)
        return content, filename, content_type

    @staticmethod
    def _iter_response_bytes(response: Any) -> Iterable[bytes]:
        if hasattr(response, "iter_bytes"):
            return response.iter_bytes(chunk_size=None)
        return response.iter_content(chunk_size=64 * 1024)

    def _resolve_filename_from_response(self, *, url: str, canonical_ext: str) -> str:
        parsed = urlparse(url)
        candidate = Path(parsed.path).name.strip()
        if candidate:
            candidate_path = Path(candidate)
            if candidate_path.stem.strip():
                return f"{candidate_path.stem}{canonical_ext}"

        return f"downloaded_image{canonical_ext}"

    @staticmethod
    def _validate_image_response_content_type(content_type: str | None) -> None:
        if content_type and not content_type.startswith("image/"):
            raise ValidationError(f"content-type must be image/*, got {content_type}")

    def _validate_image_file_metadata(self, *, filename: str, content_type: str | None) -> None:
        extension = Path(filename).suffix.lower()
        if extension not in file_upload_service.settings.allowed_extensions:
            raise ValidationError(f"unsupported file extension for image ingestion: {extension}")
        if content_type and not content_type.startswith("image/"):
            raise ValidationError(f"content-type must be image/*, got {content_type}")

    def _resolve_image_dimensions(self, *, content: bytes, width: int, height: int) -> tuple[int, int]:
        if width > 0 and height > 0:
            return width, height
        _, (detected_width, detected_height) = validate_image_bytes(content)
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
        return asyncio.run(file_upload_service.upload_file(content, **kwargs))
