"""DB-persistence tests for asset_item_job_logs: writers and cascade delete."""

from unittest.mock import patch

import sqlalchemy as sa
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    SiteCheckStatus,
)
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService
from tests.fixtures.assets import make_test_asset_item


class _FakeCaptureClient:
    def capture(self, url, *, browser=None):
        return b"png bytes"


def _make_link_asset(db_test, **link_overrides) -> AssetItemModel:
    asset = make_test_asset_item(
        title="Link asset",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="",
    )
    db_test.add(asset)
    db_test.flush()

    link_defaults = dict(
        asset_item_id=asset.id,
        url="https://example.com",
        link_type="other",
    )
    link_defaults.update(link_overrides)
    db_test.add(AssetItemLinkModel(**link_defaults))
    db_test.commit()
    return asset


def test_link_screenshot_sync_writes_job_log_on_success(
    db_test, configure_upload_dirs, monkeypatch
):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "screenshot_enabled", True)
    asset = _make_link_asset(db_test)

    service = LinkScreenshotSyncService(session=db_test, capture_client=_FakeCaptureClient())
    result = service.sync_screenshot(asset.id, source="cron")

    assert result.status == "synced"
    job_log = db_test.query(AssetItemJobLogModel).filter_by(asset_item_id=asset.id).one()
    assert job_log.kind == "link_screenshot_sync"
    assert job_log.status == "succeeded"
    assert job_log.source == "cron"


def test_link_site_check_writes_job_log_with_http_status(db_test):
    asset = _make_link_asset(db_test)

    service = LinkSiteCheckService(session=db_test)
    with patch.object(service, "_fetch_status", return_value=(200, SiteCheckStatus.OK)):
        result = service.check_site(asset.id, source="api")

    assert result.status == "ok"
    job_log = db_test.query(AssetItemJobLogModel).filter_by(asset_item_id=asset.id).one()
    assert job_log.kind == "link_site_check"
    assert job_log.status == "succeeded"
    assert job_log.source == "api"
    assert job_log.detail["http_status"] == 200


def test_link_site_check_writes_failed_job_log_for_error_status(db_test):
    asset = _make_link_asset(db_test)

    service = LinkSiteCheckService(session=db_test)
    with patch.object(service, "_fetch_status", return_value=(500, SiteCheckStatus.ERROR)):
        result = service.check_site(asset.id)

    assert result.status == "error"
    job_log = db_test.query(AssetItemJobLogModel).filter_by(asset_item_id=asset.id).one()
    assert job_log.kind == "link_site_check"
    assert job_log.status == "failed"
    assert job_log.source == "manual"
    assert job_log.detail["http_status"] == 500


def test_cascade_delete_asset_deletes_job_logs():
    # job_logs relies on passive_deletes / the DB's ON DELETE CASCADE (same as
    # verification_logs), which SQLite only enforces when foreign_keys is
    # turned on for the connection, and that setting cannot be flipped back
    # off mid-transaction. The shared `db_test` fixture keeps one connection
    # alive (via StaticPool) across the whole test session, and PRAGMA state
    # survives that fixture's rollback-based isolation, so enabling it there
    # would leak into every later test on the same connection
    # (fast-domain#359). Use a throwaway engine instead, entirely
    # independent of the shared connection.
    from repom.database import Base

    engine = sa.create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )

    @sa.event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    try:
        Base.metadata.create_all(bind=engine)
        with Session(engine) as session:
            asset = _make_link_asset(session)
            service = LinkSiteCheckService(session=session)
            with patch.object(
                service, "_fetch_status", return_value=(200, SiteCheckStatus.OK)
            ):
                service.check_site(asset.id)

            job_log_id = (
                session.query(AssetItemJobLogModel)
                .filter_by(asset_item_id=asset.id)
                .one()
                .id
            )

            session.delete(session.get(AssetItemModel, asset.id))
            session.commit()

            # The row above is now gone server-side even though the ORM
            # object is still cached in this session's identity map.
            # expire_all() forces the next get() to re-query instead of
            # returning that stale cached instance.
            session.expire_all()
            assert session.get(AssetItemJobLogModel, job_log_id) is None
    finally:
        engine.dispose()
