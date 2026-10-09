"""Reusable callback-based ingestion loops for image asset link rows."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from fast_domain.assets.services.asset_link_lifecycle import (
    has_active_asset,
    is_deleted,
    mark_link_missing,
    mark_link_seen,
    score_asset_link,
)
from fast_domain.exceptions import ServiceError
from fast_domain.redaction import redact_url_userinfo

AssetIngestor = Callable[[str], Any]
AssetLinkFactory = Callable[[int, int, Any, str], Any]
FailureLabelFactory = Callable[[Any], str]
ServiceErrorHandler = Callable[[str, ServiceError], None]
SourceUrlGetter = Callable[[Any], str]
StatusSetter = Callable[[Any, str], None]


def sync_role_asset_links(
    *,
    session: Any,
    parent_id: int,
    roles_and_urls: list[tuple[Any, str]],
    existing_links: list[Any],
    make_link: AssetLinkFactory,
    ingest_image: AssetIngestor,
    is_valid_url: Callable[[str], bool],
    failure_label: FailureLabelFactory | None = None,
    on_ingest_error: ServiceErrorHandler | None = None,
    display_order_for: Callable[[Any, str, int], int | None] | None = None,
) -> dict[str, int]:
    now = datetime.now(UTC)
    created_or_updated = 0
    soft_deleted = 0
    changed = False
    seen_keys: set[tuple[Any, str]] = set()
    existing_by_key = {
        (link.role, link.source_url): link
        for link in existing_links
        if getattr(link, "source_url", None)
    }
    existing_by_role: dict[Any, list[Any]] = {}
    for link in existing_links:
        existing_by_role.setdefault(link.role, []).append(link)

    for index, (role, source_url) in enumerate(roles_and_urls):
        if not source_url or not is_valid_url(source_url):
            marked_any = _mark_role_missing(existing_by_role, role=role, now=now)
            soft_deleted += marked_any
            changed = changed or bool(marked_any)
            continue

        seen_keys.add((role, source_url))
        existing = existing_by_key.get((role, source_url))
        display_order = (
            display_order_for(role, source_url, index) if display_order_for is not None else None
        )
        if existing is not None and not is_deleted(existing) and has_active_asset(existing):
            mark_link_seen(existing, asset=existing.asset_item, now=now, display_order=display_order)
            changed = True
            continue

        try:
            asset = ingest_image(source_url)
        except ServiceError as exc:
            if on_ingest_error is None:
                raise
            label = failure_label(role) if failure_label is not None else str(role)
            on_ingest_error(_ingest_error_label(label, source_url), exc)
            marked_any = _mark_role_missing(existing_by_role, role=role, now=now)
            soft_deleted += marked_any
            changed = changed or bool(marked_any)
            continue

        link = _upsert_asset_link(
            session=session,
            existing=existing,
            parent_id=parent_id,
            asset=asset,
            role=role,
            source_url=source_url,
            make_link=make_link,
            now=now,
            display_order=display_order,
        )
        existing_by_key[(role, source_url)] = link
        changed = True
        created_or_updated += 1

    for link in existing_links:
        if (link.role, link.source_url) not in seen_keys:
            marked = mark_link_missing(link, now=now)
            soft_deleted += int(marked)
            changed = changed or marked

    if changed:
        session.flush()

    return {
        "created_or_updated": created_or_updated,
        "soft_deleted": soft_deleted,
    }


def sync_child_thumbnail_asset_links(
    *,
    session: Any,
    records: list[Any],
    existing_links: list[Any],
    parent_id_attr: str,
    get_source_url: SourceUrlGetter,
    set_status: StatusSetter,
    make_link: AssetLinkFactory,
    role: Any,
    ingest_image: AssetIngestor,
    is_valid_url: Callable[[str], bool],
    status_empty: str,
    status_missing: str,
    status_ready: str,
    failure_label: FailureLabelFactory | None = None,
    on_ingest_error: ServiceErrorHandler | None = None,
) -> dict[str, int]:
    now = datetime.now(UTC)
    created_or_updated = 0
    soft_deleted = 0
    changed = False
    links_by_record: dict[int, list[Any]] = {}
    for link in existing_links:
        links_by_record.setdefault(getattr(link, parent_id_attr), []).append(link)

    for record in records:
        record_links = links_by_record.get(record.id, [])
        link_by_url = {link.source_url: link for link in record_links}
        source_url = get_source_url(record)

        if not source_url or not is_valid_url(source_url):
            for link in record_links:
                marked = mark_link_missing(link, now=now)
                soft_deleted += int(marked)
                changed = changed or marked
            changed = _set_status_if_changed(
                record,
                status_empty if not source_url else status_missing,
                set_status,
            ) or changed
            continue

        existing = link_by_url.get(source_url)
        if existing is not None and not is_deleted(existing) and has_active_asset(existing):
            mark_link_seen(existing, asset=existing.asset_item, now=now)
            changed = True
            changed = _set_status_if_changed(record, status_ready, set_status) or changed
            for link in record_links:
                if link.source_url != source_url:
                    marked = mark_link_missing(link, now=now)
                    soft_deleted += int(marked)
                    changed = changed or marked
            continue

        try:
            asset = ingest_image(source_url)
        except ServiceError as exc:
            if on_ingest_error is None:
                raise
            label = failure_label(record) if failure_label is not None else str(record.id)
            on_ingest_error(_ingest_error_label(label, source_url), exc)
            for link in record_links:
                marked = mark_link_missing(link, now=now)
                soft_deleted += int(marked)
                changed = changed or marked
            changed = _set_status_if_changed(record, status_missing, set_status) or changed
            continue

        link = _upsert_asset_link(
            session=session,
            existing=existing,
            parent_id=record.id,
            asset=asset,
            role=role,
            source_url=source_url,
            make_link=make_link,
            now=now,
        )
        link_by_url[source_url] = link
        links_by_record.setdefault(record.id, []).append(link)
        changed = _set_status_if_changed(record, status_ready, set_status) or changed
        created_or_updated += 1
        for old_link in record_links:
            if old_link.source_url != source_url:
                marked = mark_link_missing(old_link, now=now)
                soft_deleted += int(marked)
                changed = changed or marked

    if changed:
        session.flush()

    return {
        "created_or_updated": created_or_updated,
        "soft_deleted": soft_deleted,
    }


def _upsert_asset_link(
    *,
    session: Any,
    existing: Any | None,
    parent_id: int,
    asset: Any,
    role: Any,
    source_url: str,
    make_link: AssetLinkFactory,
    now: datetime,
    display_order: int | None = None,
) -> Any:
    if existing is None:
        link = make_link(parent_id, asset.id, role, source_url)
        if display_order is not None:
            link.display_order = display_order
        link.is_current_source = True
        link.first_seen_at = now
        link.last_seen_at = now
        link.selection_score = score_asset_link(
            asset=asset,
            is_current_source=True,
            is_preferred=bool(getattr(link, "is_preferred", False)),
        )
        session.add(link)
        return link

    existing.asset_item_id = asset.id
    existing.source_url = source_url
    mark_link_seen(existing, asset=asset, now=now, display_order=display_order)
    return existing


def _mark_role_missing(existing_by_role: dict[Any, list[Any]], *, role: Any, now: datetime) -> int:
    changed = 0
    for link in existing_by_role.get(role, []):
        changed += int(mark_link_missing(link, now=now))
    return changed


def _set_status_if_changed(record: Any, status: str, set_status: StatusSetter) -> bool:
    if getattr(record, "status", None) == status:
        return False
    set_status(record, status)
    return True


def _ingest_error_label(label: str, source_url: str) -> str:
    safe_url = redact_url_userinfo(
        source_url,
        replacement="REDACTED",
        preserve_username=False,
    )
    host = urlsplit(safe_url).hostname or ""
    if not host:
        return label
    return f"{label}, url_host={host}"
