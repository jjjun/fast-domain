"""Link asset type strategy with URL metadata extraction."""

from datetime import datetime
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx
import requests
from bs4 import BeautifulSoup

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel, VALID_LINK_TYPES
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError


class LinkStrategy(AssetTypeStrategy):
    """Link type specific logic with URL metadata extraction."""

    ALLOWED_UPDATE_FIELDS = {"url", "link_type", "site_name", "description", "note"}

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
            meta = dict(metadata)
            meta.update(
                {
                    "created_at": datetime.now().isoformat(),
                    "source": "link",
                }
            )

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
            )

            service.session.add(asset_item)
            await service.session.flush()

            link_model.asset_item_id = asset_item.id
            service.session.add(link_model)
            await service.session.commit()

            await service.session.refresh(asset_item)
            await service.session.refresh(link_model)

            return asset_item
        except Exception as exc:
            await service.session.rollback()

            if isinstance(exc, (ValidationError, DuplicateResourceError)):
                raise
            raise ServiceError(f"Failed to create Link asset: {exc}") from exc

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

    def validate_update(self, data: Dict[str, Any]) -> None:
        if "url" in data:
            url = data["url"]
            if url is not None and (not url or not url.strip()):
                raise ValueError("url cannot be empty string")
            if url is not None and not self._is_valid_url(url):
                raise ValueError("url must be a valid http or https URL")

        if "link_type" in data:
            link_type = data["link_type"]
            if link_type is not None and link_type not in VALID_LINK_TYPES:
                raise ValueError(
                    f"link_type must be one of {VALID_LINK_TYPES}, got '{link_type}'"
                )

        invalid_fields = set(data.keys()) - self.ALLOWED_UPDATE_FIELDS - {"type", "title"}
        if invalid_fields:
            raise ValueError(
                f"Invalid fields for link update: {invalid_fields}. "
                f"Allowed fields: {self.ALLOWED_UPDATE_FIELDS}"
            )

    def apply_update(self, asset_item: AssetItemModel, data: Dict[str, Any]) -> None:
        if not asset_item.link:
            raise ValueError("Asset item does not have link details")

        link_model = asset_item.link

        if "url" in data:
            link_model.url = data["url"]

        if "link_type" in data:
            link_model.link_type = data["link_type"]

        if "site_name" in data:
            link_model.site_name = data["site_name"]

        if "description" in data:
            link_model.description = data["description"]

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        url = kwargs.get("url")

        if not url:
            return None

        try:
            metadata = self._fetch_from_url(url)
            return {
                "title": metadata.get("title", ""),
                "site_name": metadata.get("site_name", ""),
                "description": metadata.get("description", ""),
            }
        except Exception:
            return self._build_fallback_metadata(url)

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
        except Exception:
            return self._build_fallback_metadata(url)

    def _is_valid_url(self, url: str) -> bool:
        try:
            result = urlparse(url)
            return all([result.scheme, result.netloc]) and result.scheme in ("http", "https")
        except Exception:
            return False

    def _fetch_from_url(self, url: str) -> Dict[str, Any]:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/91.0.4472.124 Safari/537.36"
            )
        }

        response = requests.get(url, headers=headers, timeout=self.timeout)
        response.raise_for_status()
        return self._extract_metadata_from_html(url=url, html=response.content)

    async def _fetch_from_url_async(self, url: str) -> Dict[str, Any]:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/91.0.4472.124 Safari/537.36"
            )
        }

        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()

        return self._extract_metadata_from_html(url=url, html=response.content)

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
