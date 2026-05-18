from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from fast_domain.assets.services.asset_ingestion_loops import sync_role_asset_links
from fast_domain.assets.services.asset_link_lifecycle import (
    asset_quality_score,
    has_active_asset,
    mark_link_missing,
    mark_link_seen,
    score_asset_link,
)
from fast_domain.exceptions import ServiceError


class _Link(SimpleNamespace):
    def restore(self):
        self.is_deleted = False


class _Session:
    def __init__(self):
        self.added = []
        self.flushed = False

    def add(self, value):
        self.added.append(value)

    def flush(self):
        self.flushed = True


def _asset(asset_id=1, *, width=100, height=50, deleted=False):
    return SimpleNamespace(
        id=asset_id,
        image=SimpleNamespace(width=width, height=height),
        is_deleted=deleted,
    )


def test_asset_quality_score_uses_image_dimensions():
    assert asset_quality_score(_asset(width=400, height=250)) == 1.0


def test_score_asset_link_adds_current_source_and_preferred_bonuses():
    score = score_asset_link(
        asset=_asset(width=100, height=100),
        is_current_source=True,
        is_preferred=True,
    )

    assert score == 10001.1


def test_has_active_asset_rejects_missing_or_deleted_asset():
    assert has_active_asset(SimpleNamespace(asset_item=_asset(deleted=False))) is True
    assert has_active_asset(SimpleNamespace(asset_item=_asset(deleted=True))) is False
    assert has_active_asset(SimpleNamespace(asset_item=None)) is False


def test_mark_link_seen_restores_and_updates_lifecycle_fields():
    now = datetime(2026, 5, 18, tzinfo=UTC)
    link = _Link(
        is_deleted=True,
        first_seen_at=None,
        last_seen_at=None,
        last_missing_at=now,
        is_current_source=False,
        is_preferred=False,
        display_order=99,
    )

    mark_link_seen(link, asset=_asset(width=10, height=20), now=now, display_order=2)

    assert link.is_deleted is False
    assert link.display_order == 2
    assert link.first_seen_at == now
    assert link.last_seen_at == now
    assert link.last_missing_at is None
    assert link.is_current_source is True
    assert link.selection_score == 1.002


def test_mark_link_missing_clears_current_source_and_rescores_active_asset():
    now = datetime(2026, 5, 18, tzinfo=UTC)
    link = _Link(
        is_deleted=False,
        is_current_source=True,
        is_preferred=True,
        asset_item=_asset(width=100, height=100),
    )

    changed = mark_link_missing(link, now=now)

    assert changed is True
    assert link.is_current_source is False
    assert link.last_missing_at == now
    assert link.selection_score == 10000.1


def test_sync_role_asset_links_creates_updates_and_marks_missing():
    session = _Session()
    existing = _Link(
        role="old",
        source_url="https://example.com/old.png",
        is_deleted=False,
        is_current_source=True,
        is_preferred=False,
        asset_item=_asset(asset_id=4),
    )
    ingested_asset = _asset(asset_id=10, width=20, height=20)

    def make_link(parent_id, asset_item_id, role, source_url):
        return _Link(
            parent_id=parent_id,
            asset_item_id=asset_item_id,
            role=role,
            source_url=source_url,
            is_deleted=False,
            is_current_source=False,
            is_preferred=False,
        )

    result = sync_role_asset_links(
        session=session,
        parent_id=1,
        roles_and_urls=[
            ("cover", "https://example.com/cover.png"),
        ],
        existing_links=[existing],
        make_link=make_link,
        ingest_image=lambda url: ingested_asset,
        is_valid_url=lambda url: url.startswith("https://"),
    )

    assert result == {"created_or_updated": 1, "soft_deleted": 1}
    assert session.flushed is True
    assert session.added[0].role == "cover"
    assert session.added[0].asset_item_id == 10
    assert existing.is_current_source is False


def test_sync_role_asset_links_handles_ingest_error_and_marks_role_missing():
    session = _Session()
    errors = []
    existing = _Link(
        role="cover",
        source_url="https://example.com/cover.png",
        is_deleted=True,
        is_current_source=True,
        is_preferred=False,
        asset_item=_asset(asset_id=4),
    )

    result = sync_role_asset_links(
        session=session,
        parent_id=1,
        roles_and_urls=[
            ("cover", "https://example.com/cover.png"),
        ],
        existing_links=[existing],
        make_link=lambda *args: None,
        ingest_image=lambda url: (_ for _ in ()).throw(ServiceError("download failed")),
        is_valid_url=lambda url: True,
        on_ingest_error=lambda label, exc: errors.append((label, str(exc))),
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 1}
    assert errors == [("cover, url=https://example.com/cover.png", "download failed")]
    assert existing.is_current_source is False
