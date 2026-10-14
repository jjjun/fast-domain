"""Link asset type strategy with URL metadata extraction."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_link import (
    VALID_LINK_TYPES,
    AssetItemLinkModel,
)
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import build_guarded_async_httpx_client
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.egress.url_guard import (
    UnsafeExternalUrlError,
    validate_external_fetch_url_async,
)
from fast_domain.exceptions import DuplicateResourceError, ValidationError

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/91.0.4472.124 Safari/537.36"
)
_HTML_PARSE_EXECUTOR = ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="link-html-parse",
)


class LinkStrategy(AssetTypeStrategy):
    """Link type specific logic with URL metadata extraction."""

    def __init__(self, timeout: int = 10):
        self.timeout = timeout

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

        url: str = type_specific_params.get("url", "").strip()
        link_type: str = type_specific_params.get("link_type", "other").strip()
        site_name_raw = type_specific_params.get("site_name")
        site_name: str = site_name_raw.strip() if site_name_raw else ""
        description_raw = type_specific_params.get("description")
        description: str = description_raw.strip() if description_raw else ""

        if not url:
            raise ValidationError("url is required for Link asset")

        metadata = metadata or {}
        identity_type, identity_key = AssetIdentityService.build_link_identity(url)
        await AssetIdentityService.ensure_unique_identity(
            service.asset_repo,
            identity_type,
            identity_key,
        )

        url_metadata = await self.fetch_metadata_async(url=url)
        if not url_metadata:
            raise ValidationError("Failed to fetch metadata from URL")

        if not title:
            title = url_metadata.get("title", "")
            if not title:
                parsed = urlparse(url)
                title = f"Link: {parsed.netloc}"

        if not site_name:
            site_name = url_metadata.get("site_name", "")

        if not description:
            description = url_metadata.get("description", "")

        try:
            self.validate_create(
                {
                    "title": title,
                    "url": url,
                    "link_type": link_type,
                }
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        try:
            meta = self._stamp_meta(metadata, source="link")

            link_model = AssetItemLinkModel(
                url=url,
                link_type=link_type,
                site_name=site_name,
                description=description,
            )

            asset_item = AssetItemModel(
                title=title,
                type=AssetType.LINK,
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
                detail_model=link_model,
            )
        except Exception as exc:
            await service.session.rollback()

            if isinstance(exc, (ValidationError, DuplicateResourceError)):
                raise
            raise_asset_service_error(__name__, "Failed to create link asset", exc)

    def validate_create(self, data: Dict[str, Any]) -> None:
        if not data.get("title") or not data["title"].strip():
            raise ValueError("title cannot be empty")

        if not data.get("url") or not data["url"].strip():
            raise ValueError("url cannot be empty")
        if not self._is_valid_url(data["url"]):
            raise ValueError("url must be a valid http or https URL")

        link_type = data.get("link_type", "other")
        if link_type not in VALID_LINK_TYPES:
            raise ValueError(
                f"link_type must be one of {VALID_LINK_TYPES}, got '{link_type}'"
            )

    async def fetch_metadata_async(self, **kwargs) -> Optional[Dict[str, Any]]:
        url = kwargs.get("url")

        if not url:
            return None

        try:
            metadata = await self._fetch_from_url_async(url)
            return {
                "title": metadata.get("title", ""),
                "site_name": metadata.get("site_name", ""),
                "description": metadata.get("description", ""),
            }
        except (UnsafeExternalUrlError, ProxyRequiredError):
            raise
        except Exception:
            return self._build_fallback_metadata(url)

    def _is_valid_url(self, url: str) -> bool:
        try:
            result = urlparse(url)
            return all([result.scheme, result.netloc]) and result.scheme in ("http", "https")
        except Exception:
            return False

    async def _fetch_from_url_async(self, url: str) -> Dict[str, Any]:
        deadline = ExternalFetchDeadline(
            fast_domain_config.assets.external_fetch_deadline_seconds
        )
        try:
            async with asyncio.timeout_at(deadline.expires_at):
                return await self._fetch_from_url_with_deadline(url, deadline)
        except TimeoutError as exc:
            raise httpx.TimeoutException(
                f"link metadata fetch exceeded its {deadline.timeout_seconds:g} second deadline"
            ) from exc

    async def _fetch_from_url_with_deadline(
        self,
        url: str,
        deadline: ExternalFetchDeadline,
    ) -> Dict[str, Any]:
        headers = {"User-Agent": _USER_AGENT}
        cfg = fast_domain_config.assets
        deadline.check()
        validated_url = await validate_external_fetch_url_async(
            url,
            allowed_hosts=cfg.external_fetch_allowed_hosts,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        )
        current_url = validated_url.url
        resolved_addresses = {
            (validated_url.hostname, validated_url.port): validated_url.ip
        }

        async with build_guarded_async_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(self.timeout),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
            resolved_addresses=resolved_addresses,
        ) as client:
            for _ in range(cfg.external_fetch_max_redirects + 1):
                deadline.check()
                async with client.stream("GET", current_url, headers=headers) as response:
                    deadline.check()
                    if 300 <= response.status_code < 400:
                        location = response.headers.get("location")
                        current_url = await self._validate_redirect_url_async(
                            base_url=current_url,
                            location=location or "",
                            allowed_hosts=cfg.external_fetch_allowed_hosts,
                            allow_private_networks=cfg.external_fetch_allow_private_networks,
                            resolved_addresses=resolved_addresses,
                        )
                        continue
                    response.raise_for_status()
                    content = await self._read_bounded_response_bytes(
                        response,
                        max_bytes=cfg.external_fetch_max_response_bytes,
                        deadline=deadline,
                    )
                return await self._extract_metadata_with_deadline(
                    url=current_url,
                    html=content,
                    deadline=deadline,
                )

        raise UnsafeExternalUrlError("too many redirects while fetching URL metadata")

    @staticmethod
    async def _read_bounded_response_bytes(
        response,
        *,
        max_bytes: int,
        deadline: ExternalFetchDeadline | None = None,
    ) -> bytes:
        content_length = response.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError:
                declared_size = None
            if declared_size is not None and declared_size > max_bytes:
                raise UnsafeExternalUrlError("url response exceeds max size")

        chunks: list[bytes] = []
        total_size = 0
        async for chunk in response.aiter_bytes():
            if deadline is not None:
                deadline.check()
            total_size += len(chunk)
            if total_size > max_bytes:
                raise UnsafeExternalUrlError("url response exceeds max size")
            chunks.append(chunk)
        if deadline is not None:
            deadline.check()
        return b"".join(chunks)

    async def _extract_metadata_with_deadline(
        self,
        *,
        url: str,
        html: bytes,
        deadline: ExternalFetchDeadline,
    ) -> Dict[str, Any]:
        deadline.check()
        future = _HTML_PARSE_EXECUTOR.submit(
            self._extract_metadata_from_html,
            url=url,
            html=html,
        )
        try:
            result = await asyncio.wait_for(
                asyncio.wrap_future(future),
                timeout=deadline.remaining_seconds,
            )
        except TimeoutError as exc:
            future.cancel()
            raise httpx.TimeoutException(
                f"link metadata parsing exceeded its {deadline.timeout_seconds:g} second deadline"
            ) from exc
        deadline.check()
        return result

    @staticmethod
    async def _validate_redirect_url_async(
        *,
        base_url: str,
        location: str,
        allowed_hosts: list[str] | None,
        allow_private_networks: bool,
        resolved_addresses: dict[tuple[str, int], str],
    ) -> str:
        if not location:
            raise UnsafeExternalUrlError("redirect location is empty")
        validated_url = await validate_external_fetch_url_async(
            urljoin(base_url, location),
            allowed_hosts=allowed_hosts,
            allow_private_networks=allow_private_networks,
            validated_addresses=resolved_addresses,
        )
        resolved_addresses[(validated_url.hostname, validated_url.port)] = validated_url.ip
        return validated_url.url

    def _extract_metadata_from_html(self, *, url: str, html: bytes) -> Dict[str, Any]:
        soup = BeautifulSoup(html, "html.parser")

        title = ""
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            title = og_title["content"]

        if not title:
            twitter_title = soup.find("meta", attrs={"name": "twitter:title"})
            if twitter_title and twitter_title.get("content"):
                title = twitter_title["content"]

        if not title and soup.title:
            title = soup.title.string

        if not title:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

        site_name = ""
        og_site_name = soup.find("meta", property="og:site_name")
        if og_site_name and og_site_name.get("content"):
            site_name = og_site_name["content"]
        else:
            parsed = urlparse(url)
            site_name = parsed.netloc

        description = ""
        og_description = soup.find("meta", property="og:description")
        if og_description and og_description.get("content"):
            description = og_description["content"]
        else:
            meta_description = soup.find("meta", attrs={"name": "description"})
            if meta_description and meta_description.get("content"):
                description = meta_description["content"]

        return {
            "title": title.strip() if title else "",
            "site_name": site_name.strip() if site_name else "",
            "description": description.strip() if description else "",
        }

    def _build_fallback_metadata(self, url: str) -> Dict[str, str]:
        parsed = urlparse(url)
        return {
            "title": "",
            "site_name": parsed.netloc,
            "description": "",
        }
