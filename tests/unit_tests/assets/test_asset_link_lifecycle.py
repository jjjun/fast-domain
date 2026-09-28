from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from fast_domain.assets.services.asset_ingestion_loops import (
    sync_child_thumbnail_asset_links,
    sync_role_asset_links,
)
from fast_domain.assets.services.asset_link_lifecycle import (
    asset_quality_score,
    has_active_asset,
    mark_link_missing,
    mark_link_seen,
    not_deleted_filter,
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


def test_not_deleted_filter_prefers_deleted_at_column():
    class _Column:
        def __init__(self, name):
            self.name = name

        def is_(self, value):
            return ("is", self.name, value)

    class _Model:
        deleted_at = _Column("deleted_at")
        is_deleted = _Column("is_deleted")

    assert not_deleted_filter(_Model) == ("is", "deleted_at", None)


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


def test_sync_role_asset_links_flushes_reactivated_link_without_other_changes():
    session = _Session()
    existing = _Link(
        role="cover",
        source_url="https://example.com/cover.png",
        is_deleted=False,
        is_current_source=False,
        is_preferred=False,
        asset_item=_asset(asset_id=4),
    )

    result = sync_role_asset_links(
        session=session,
        parent_id=1,
        roles_and_urls=[("cover", "https://example.com/cover.png")],
        existing_links=[existing],
        make_link=lambda *args: None,
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 0}
    assert existing.is_current_source is True
    assert session.flushed is True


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
    assert errors == [("cover, url_host=example.com", "download failed")]
    assert existing.is_current_source is False


def test_sync_child_thumbnail_asset_links_creates_link_and_sets_ready_status():
    session = _Session()
    record = SimpleNamespace(id=7, thumbnail_url="https://example.com/thumb.png", status=None)
    asset = _asset(asset_id=12, width=20, height=20)

    def make_link(parent_id, asset_item_id, role, source_url):
        return _Link(
            child_id=parent_id,
            asset_item_id=asset_item_id,
            role=role,
            source_url=source_url,
            is_deleted=False,
            is_current_source=False,
            is_preferred=False,
        )

    result = sync_child_thumbnail_asset_links(
        session=session,
        records=[record],
        existing_links=[],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=make_link,
        role="thumbnail",
        ingest_image=lambda url: asset,
        is_valid_url=lambda url: url.startswith("https://"),
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
    )

    assert result == {"created_or_updated": 1, "soft_deleted": 0}
    assert record.status == "ready"
    assert session.flushed is True
    assert session.added[0].child_id == 7
    assert session.added[0].asset_item_id == 12


def test_sync_child_thumbnail_asset_links_marks_empty_url_missing_and_sets_empty_status():
    session = _Session()
    record = SimpleNamespace(id=7, thumbnail_url="", status=None)
    existing = _Link(
        child_id=7,
        role="thumbnail",
        source_url="https://example.com/old.png",
        is_deleted=False,
        is_current_source=True,
        is_preferred=False,
        asset_item=_asset(asset_id=4),
    )

    result = sync_child_thumbnail_asset_links(
        session=session,
        records=[record],
        existing_links=[existing],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=lambda *args: None,
        role="thumbnail",
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 1}
    assert record.status == "empty"
    assert existing.is_current_source is False
    assert session.flushed is True


def test_sync_child_thumbnail_asset_links_reuses_active_link_and_marks_old_url_missing():
    session = _Session()
    record = SimpleNamespace(id=7, thumbnail_url="https://example.com/current.png", status=None)
    active = _Link(
        child_id=7,
        role="thumbnail",
        source_url="https://example.com/current.png",
        is_deleted=False,
        is_current_source=False,
        is_preferred=False,
        asset_item=_asset(asset_id=4),
    )
    old = _Link(
        child_id=7,
        role="thumbnail",
        source_url="https://example.com/old.png",
        is_deleted=False,
        is_current_source=True,
        is_preferred=False,
        asset_item=_asset(asset_id=5),
    )

    result = sync_child_thumbnail_asset_links(
        session=session,
        records=[record],
        existing_links=[active, old],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=lambda *args: None,
        role="thumbnail",
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 1}
    assert record.status == "ready"
    assert active.is_current_source is True
    assert old.is_current_source is False
    assert session.flushed is True


def test_sync_child_thumbnail_asset_links_flushes_reactivated_link_without_other_changes():
    session = _Session()
    record = SimpleNamespace(id=7, thumbnail_url="https://example.com/current.png", status="ready")
    existing = _Link(
        child_id=7,
        role="thumbnail",
        source_url="https://example.com/current.png",
        is_deleted=False,
        is_current_source=False,
        is_preferred=False,
        asset_item=_asset(asset_id=4),
    )

    result = sync_child_thumbnail_asset_links(
        session=session,
        records=[record],
        existing_links=[existing],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=lambda *args: None,
        role="thumbnail",
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 0}
    assert existing.is_current_source is True
    assert session.flushed is True


def test_sync_child_thumbnail_asset_links_skips_flush_when_empty_status_is_unchanged():
    session = _Session()
    record = SimpleNamespace(id=7, thumbnail_url="", status="empty")

    result = sync_child_thumbnail_asset_links(
        session=session,
        records=[record],
        existing_links=[],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=lambda *args: None,
        role="thumbnail",
        ingest_image=lambda url: None,
        is_valid_url=lambda url: True,
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 0}
    assert session.flushed is False


def test_sync_child_thumbnail_asset_links_handles_ingest_error_with_callback():
    session = _Session()
    errors = []
    record = SimpleNamespace(id=7, thumbnail_url="https://example.com/current.png", status=None)
    existing = _Link(
        child_id=7,
        role="thumbnail",
        source_url="https://example.com/old.png",
        is_deleted=False,
        is_current_source=True,
        is_preferred=False,
        asset_item=_asset(asset_id=5),
    )

    result = sync_child_thumbnail_asset_links(
        session=session,
        records=[record],
        existing_links=[existing],
        parent_id_attr="child_id",
        get_source_url=lambda item: item.thumbnail_url,
        set_status=lambda item, status: setattr(item, "status", status),
        make_link=lambda *args: None,
        role="thumbnail",
        ingest_image=lambda url: (_ for _ in ()).throw(ServiceError("download failed")),
        is_valid_url=lambda url: True,
        status_empty="empty",
        status_missing="missing",
        status_ready="ready",
        failure_label=lambda item: f"record={item.id}",
        on_ingest_error=lambda label, exc: errors.append((label, str(exc))),
    )

    assert result == {"created_or_updated": 0, "soft_deleted": 1}
    assert record.status == "missing"
    assert errors == [("record=7, url_host=example.com", "download failed")]
    assert existing.is_current_source is False
    assert session.flushed is True
