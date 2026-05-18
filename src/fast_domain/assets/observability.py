"""Pure helpers for consumer-owned asset link observability fields."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

from fast_domain.assets.services.asset_link_lifecycle import is_deleted

THUMBNAIL_STATUS_EMPTY = "empty"
THUMBNAIL_STATUS_READY = "ready"
THUMBNAIL_STATUS_MISSING = "missing"


def is_valid_http_url(url: str | None) -> bool:
    parsed = urlparse((url or "").strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def normalize_observed_urls(
    values: Iterable[Any],
    *,
    require_http: bool = False,
) -> list[str]:
    urls: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        normalized = value.strip()
        if not normalized:
            continue
        if require_http and not is_valid_http_url(normalized):
            continue
        if normalized not in urls:
            urls.append(normalized)
    return urls


def live_asset_source_urls(asset_links: Iterable[Any] | None) -> set[str]:
    live_sources: set[str] = set()
    for link in asset_links or []:
        if is_deleted(link):
            continue
        if getattr(link, "is_current_source", True) is False:
            continue
        if getattr(link, "asset_item_id", None) is None:
            continue

        source_url = getattr(link, "source_url", None)
        if not isinstance(source_url, str) or not source_url.strip():
            continue

        asset = getattr(link, "asset_item", None)
        if asset is not None and is_deleted(asset):
            continue

        live_sources.add(source_url.strip())
    return live_sources


def determine_thumbnail_status(
    *,
    source_url: str | None,
    live_source_urls: set[str],
) -> str:
    normalized_url = (source_url or "").strip()
    if not normalized_url:
        return THUMBNAIL_STATUS_EMPTY
    if normalized_url in live_source_urls:
        return THUMBNAIL_STATUS_READY
    return THUMBNAIL_STATUS_MISSING


def refresh_thumbnail_observability(
    parent: Any,
    *,
    raw_urls: Iterable[Any],
    ready_count_attr: str,
    missing_count_attr: str,
    has_missing_attr: str,
    asset_links: Iterable[Any] | None = None,
    children: Iterable[Any] | None = None,
    child_url_attr: str = "thumbnail_url",
    child_status_attr: str = "thumbnail_asset_status",
) -> None:
    observed_urls = normalize_observed_urls(raw_urls)
    live_sources = live_asset_source_urls(
        getattr(parent, "asset_links", None) if asset_links is None else asset_links
    )

    missing_count = sum(1 for url in observed_urls if url not in live_sources)
    setattr(parent, ready_count_attr, len(observed_urls) - missing_count)
    setattr(parent, missing_count_attr, missing_count)
    setattr(parent, has_missing_attr, missing_count > 0)

    if children is None:
        return
    for child in children:
        setattr(
            child,
            child_status_attr,
            determine_thumbnail_status(
                source_url=getattr(child, child_url_attr, None),
                live_source_urls=live_asset_source_urls(getattr(child, "asset_links", None)),
            ),
        )
