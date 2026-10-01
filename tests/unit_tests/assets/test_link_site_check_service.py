"""Tests for LinkSiteCheckService."""

from unittest.mock import MagicMock, Mock, patch

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    SiteCheckStatus,
)
from fast_domain.assets.services.link_site_check_service import (
    LinkSiteCheckService,
)
from tests.fixtures.assets import make_test_asset_item


class TestLinkSiteCheckService:
    """Unit tests for LinkSiteCheckService."""

    def _make_link_model(self, **kwargs):
        defaults = {
            "id": 1,
            "asset_item_id": 1,
            "url": "https://example.com",
            "link_type": "other",
            "site_name": "",
            "description": "",
            "site_check_status": SiteCheckStatus.UNKNOWN,
            "site_checked_at": None,
            "site_check_http_status": None,
            "screenshot_storage_path": None,
            "screenshot_synced_at": None,
            "screenshot_sync_status": "none",
        }
        defaults.update(kwargs)
        return AssetItemLinkModel(**defaults)

    def _make_asset_with_link(self, link_kwargs=None):
        asset = make_test_asset_item(
            id=1,
            title="Test Link",
            type=AssetType.LINK,
            storage_path="",
            size_bytes=0,
            note="",
            meta={},
        )
        link = self._make_link_model(**(link_kwargs or {}))
        asset.link = link
        return asset

    def test_check_site_not_found(self):
        session = Mock()
        service = LinkSiteCheckService(session=session)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = None
        service.asset_repo = repo_mock

        result = service.check_site(999)
        assert result.status == "not_found"

    def test_check_sites_reports_not_found_for_missing_explicit_ids(self):
        session = Mock()
        service = LinkSiteCheckService(session=session)

        with patch.object(service, "_query_by_asset_ids", return_value=[]):
            with patch(
                "fast_domain.assets.services.link_site_check_service.find_soft_deleted_asset_ids",
                return_value=set(),
            ):
                results = service.check_sites(asset_ids=[999])

        assert [(result.asset_id, result.status) for result in results] == [
            (999, "not_found")
        ]

    def test_check_site_returns_ok_on_200(self):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkSiteCheckService(session=session)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch.object(service, "_fetch_status", return_value=(200, SiteCheckStatus.OK)):
            result = service.check_site(1)

        assert result.status == "ok"
        assert result.http_status == 200
        assert asset.link.site_check_status == SiteCheckStatus.OK
        assert asset.link.site_check_http_status == 200
        assert asset.link.site_checked_at is not None
        assert asset.link.site_check_attempted_at is not None
        assert asset.link.site_check_retry_count == 0

    def test_check_site_returns_redirect_on_301(self):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkSiteCheckService(session=session)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch.object(service, "_fetch_status", return_value=(301, SiteCheckStatus.REDIRECT)):
            result = service.check_site(1)

        assert result.status == "redirect"
        assert result.http_status == 301

    def test_check_site_returns_error_on_404(self):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkSiteCheckService(session=session)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch.object(service, "_fetch_status", return_value=(404, SiteCheckStatus.ERROR)):
            result = service.check_site(1)

        assert result.status == "error"
        assert result.http_status == 404

    def test_check_site_sanitizes_exception_message(self):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkSiteCheckService(session=session)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch.object(
            service,
            "_fetch_status",
            side_effect=ValueError("blocked private URL http://127.0.0.1/admin"),
        ):
            result = service.check_site(1)

        assert result.status == "error"
        assert result.message == "invalid_url"
        assert "127.0.0.1" not in result.message

    def test_check_site_handles_empty_url(self):
        asset = self._make_asset_with_link(link_kwargs={"url": ""})
        session = Mock()
        service = LinkSiteCheckService(session=session)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        result = service.check_site(1)

        assert result.status == "error"
        assert asset.link.site_check_status == SiteCheckStatus.ERROR
        assert asset.link.site_check_attempted_at is not None
        assert asset.link.site_check_retry_count == 1

    def test_check_sites_uses_bounded_parallel_fetch(self, monkeypatch):
        links = [
            self._make_link_model(asset_item_id=1, url="https://example.com/1"),
            self._make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        service = LinkSiteCheckService(session=session)
        calls = []

        monkeypatch.setattr(
            "fast_domain.assets.services.link_site_check_service.fast_domain_config.assets.site_check_parallelism",
            2,
        )

        def fake_fetch(url):
            calls.append(url)
            return 200, SiteCheckStatus.OK

        with patch.object(service, "_query_by_asset_ids", return_value=links):
            with patch.object(service, "_fetch_status", side_effect=fake_fetch):
                results = service.check_sites(asset_ids=[1, 2])

        assert calls == ["https://example.com/1", "https://example.com/2"]
        assert [result.status for result in results] == ["ok", "ok"]
        assert all(link.site_check_retry_count == 0 for link in links)

    def test_check_sites_mode_new_filters_correctly(self):
        session = Mock()
        service = LinkSiteCheckService(session=session)

        query_mock = MagicMock()
        query_mock.join.return_value = query_mock
        query_mock.options.return_value = query_mock
        query_mock.filter.return_value = query_mock
        query_mock.limit.return_value = query_mock
        query_mock.all.return_value = []
        session.query.return_value = query_mock

        service.check_sites(mode="new", limit=10)

        session.query.assert_called_once_with(AssetItemLinkModel)
        query_mock.join.assert_called_once()
        assert query_mock.filter.call_count == 2
        query_mock.limit.assert_called_once_with(10)

    def test_check_sites_invalid_mode_raises(self):
        session = Mock()
        service = LinkSiteCheckService(session=session)

        with pytest.raises(ValueError, match="Invalid mode"):
            service._query_check_candidates(mode="invalid_mode")

    def test_fetch_status_ok(self, fake_public_dns):
        session = Mock()
        service = LinkSiteCheckService(session=session)

        mock_response = Mock()
        mock_response.status_code = 200

        with patch("fast_domain.assets.services.link_site_check_service.httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_client.__enter__ = Mock(return_value=mock_client)
            mock_client.__exit__ = Mock(return_value=False)
            mock_client.head.return_value = mock_response
            mock_client_cls.return_value = mock_client

            code, status = service._fetch_status("https://example.com")

        assert code == 200
        assert status == SiteCheckStatus.OK

    def test_fetch_status_timeout(self, fake_public_dns):
        import httpx

        session = Mock()
        service = LinkSiteCheckService(session=session)

        with patch("fast_domain.assets.services.link_site_check_service.httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_client.__enter__ = Mock(return_value=mock_client)
            mock_client.__exit__ = Mock(return_value=False)
            mock_client.head.side_effect = httpx.TimeoutException("timed out")
            mock_client_cls.return_value = mock_client

            code, status = service._fetch_status("https://example.com")

        assert code is None
        assert status == SiteCheckStatus.TIMEOUT

    def test_fetch_status_rejects_private_network_url(self):
        session = Mock()
        service = LinkSiteCheckService(session=session)

        with pytest.raises(ValueError, match="non-public"):
            service._fetch_status("http://127.0.0.1/admin")
