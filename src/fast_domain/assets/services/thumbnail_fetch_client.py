"""YouTube thumbnail HTTP fetch client."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from urllib.parse import urlparse

from fast_domain.assets.services.image_validation import validate_image_bytes
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import build_guarded_httpx_client
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.egress.url_guard import (
    validate_external_fetch_url,
    validate_external_redirect_url,
)
from fast_domain.redaction import redact_url_userinfo

logger = logging.getLogger(__name__)

# Fallback thumbnail resolution order
YOUTUBE_THUMBNAIL_FALLBACKS = [
    "maxresdefault",
    "hqdefault",
    "mqdefault",
]


@dataclass(frozen=True)
class ThumbnailFetchInput:
    video_id: str
    thumbnail_url: str


class YoutubeThumbnailFetchClient:
    """Fetch YouTube thumbnail image bytes over HTTP with security checks."""

    def fetch(self, item: ThumbnailFetchInput) -> bytes | None:
        """Download thumbnail image bytes. Returns None if all attempts fail."""
        allowed_hosts = fast_domain_config.assets.thumbnail_allowed_hosts
        max_size = fast_domain_config.assets.thumbnail_max_size_bytes

        # Try the stored thumbnail_url first
        urls_to_try = [item.thumbnail_url]

        # If it's a standard YouTube thumbnail URL, also try fallback resolutions
        for resolution in YOUTUBE_THUMBNAIL_FALLBACKS:
            fallback_url = (
                f"https://img.youtube.com/vi/{item.video_id}/{resolution}.jpg"
            )
            if fallback_url not in urls_to_try:
                urls_to_try.append(fallback_url)

        deadline = ExternalFetchDeadline(
            fast_domain_config.assets.external_fetch_deadline_seconds
        )
        for url in urls_to_try:
            result = self.fetch_one(
                url,
                allowed_hosts=allowed_hosts,
                max_size=max_size,
                deadline=deadline,
            )
            if result is not None:
                return result

        return None

    def fetch_one(
        self,
        url: str,
        *,
        allowed_hosts: list[str],
        max_size: int,
        deadline: ExternalFetchDeadline | None = None,
    ) -> bytes | None:
        """Try to download an image from a URL with security checks."""
        deadline = deadline or ExternalFetchDeadline(
            fast_domain_config.assets.external_fetch_deadline_seconds
        )
        try:
            deadline.check()
            current_url = validate_external_fetch_url(
                url,
                allowed_hosts=allowed_hosts,
                allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
            )
        except ValueError as exc:
            parsed = urlparse(url)
            logger.warning(
                "Thumbnail download blocked for host %s: %s",
                parsed.hostname,
                redact_url_userinfo(str(exc)),
            )
            return None

        try:
            with build_guarded_httpx_client(
                profile=EGRESS_PROFILE_ASSETS,
                timeout=deadline.httpx_timeout(15),
                follow_redirects=False,
                allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
            ) as client:
                for _ in range(fast_domain_config.assets.external_fetch_max_redirects + 1):
                    deadline.check()
                    with client.stream("GET", current_url) as response:
                        deadline.check()
                        if 300 <= response.status_code < 400:
                            current_url = validate_external_redirect_url(
                                base_url=current_url,
                                location=response.headers.get("location") or "",
                                allowed_hosts=allowed_hosts,
                                allow_private_networks=(
                                    fast_domain_config.assets.external_fetch_allow_private_networks
                                ),
                            )
                            continue

                        if response.status_code != 200:
                            return None

                        content_type = response.headers.get("content-type", "")
                        if not content_type.startswith("image/"):
                            logger.warning("Thumbnail rejected: content-type %s", content_type)
                            return None

                        chunks = []
                        total = 0
                        for chunk in response.iter_bytes(chunk_size=None):
                            deadline.check()
                            total += len(chunk)
                            if total > max_size:
                                logger.warning(
                                    "Thumbnail rejected: size exceeds %d bytes", max_size
                                )
                                return None
                            chunks.append(chunk)
                        deadline.check()
                        break
                else:
                    logger.warning("Thumbnail rejected: too many redirects")
                    return None

            image_bytes = b"".join(chunks)

            try:
                validate_image_bytes(
                    image_bytes,
                    allowed_formats=fast_domain_config.assets.thumbnail_allowed_formats,
                )
            except Exception as exc:
                logger.warning("Thumbnail rejected: %s", redact_url_userinfo(str(exc)))
                return None

            return image_bytes
        except ProxyRequiredError:
            # An operator misconfiguration. Swallowing it here would retry the
            # fallback resolutions and burn the asset's retry budget as if
            # YouTube had 404'd.
            raise
        except Exception as exc:
            logger.debug(
                "Thumbnail download failed for %s: %s",
                redact_url_userinfo(url),
                redact_url_userinfo(str(exc)),
            )
            return None
