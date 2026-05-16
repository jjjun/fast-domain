"""Tests for LinkScreenshotSyncService."""

from contextlib import contextmanager
from pathlib import Path
import socket
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel, ScreenshotSyncStatus
from fast_domain.assets.services.bounded_parallel import ParallelOutcome
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
    _OutboundFetchBudget,
)
from tests.fixtures.assets import make_test_asset_item


class _FakeScreenshotResponse:
    def __init__(self, *, status_code=200, headers=None, chunks=None):
        self.status_code = status_code
        self.headers = headers or {"content-type": "text/html"}
        self._chunks = chunks or [b"<html></html>"]

    def iter_bytes(self, chunk_size):
        return iter(self._chunks)


class _FakeScreenshotStream:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self.response

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeScreenshotClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def stream(self, method, url, headers=None):
        self.calls.append((method, url, headers))
        return _FakeScreenshotStream(self.response)


class TestLinkScreenshotSyncService:
    """Unit tests for LinkScreenshotSyncService."""

    def _make_link_model(self, **kwargs):
        defaults = {
            "id": 1,
            "asset_item_id": 1,
            "url": "https://example.com",
            "link_type": "other",
            "site_name": "",
            "description": "",
            "site_check_status": "unknown",
            "site_checked_at": None,
            "site_check_http_status": None,
            "screenshot_storage_path": None,
            "screenshot_synced_at": None,
            "screenshot_sync_status": ScreenshotSyncStatus.NONE,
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

    def test_sync_screenshot_not_found(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = None
        service.asset_repo = repo_mock

        result = service.sync_screenshot(999)
        assert result.status == "not_found"

    def test_sync_screenshot_skips_manual_without_force(self):
        asset = self._make_asset_with_link(
            link_kwargs={"screenshot_sync_status": ScreenshotSyncStatus.MANUAL}
        )
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        result = service.sync_screenshot(1)
        assert result.status == "skipped_manual"

    def test_sync_screenshot_skipped_when_disabled(self):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config"
        ) as mock_cfg:
            mock_cfg.assets.screenshot_enabled = False
            result = service.sync_screenshot(1)

        assert result.status == "skipped_disabled"

    def test_sync_screenshot_handles_empty_url(self):
        asset = self._make_asset_with_link(link_kwargs={"url": ""})
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config"
        ) as mock_cfg:
            mock_cfg.assets.screenshot_enabled = True

            result = service.sync_screenshot(1)

        assert result.status == "failed"
        assert asset.link.screenshot_sync_status == ScreenshotSyncStatus.FAILED
        assert asset.link.screenshot_attempted_at is not None
        assert asset.link.screenshot_retry_count == 1

    def test_sync_screenshot_success(self, tmp_path):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        fake_bytes = b"\x89PNG\r\n"

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config"
        ) as mock_cfg:
            mock_cfg.assets.screenshot_enabled = True
            with patch.object(service, "_capture_screenshot", return_value=fake_bytes):
                with patch.object(service, "_save_screenshot", return_value="assets/link/link_screenshot_1.png"):
                    result = service.sync_screenshot(1)

        assert result.status == "synced"
        assert asset.link.screenshot_sync_status == ScreenshotSyncStatus.SYNCED
        assert asset.link.screenshot_storage_path == "assets/link/link_screenshot_1.png"
        assert asset.link.screenshot_synced_at is not None
        assert asset.link.screenshot_attempted_at is not None
        assert asset.link.screenshot_retry_count == 0

    def test_sync_screenshots_reuses_browser_for_batch(self, tmp_path, monkeypatch):
        links = [
            self._make_link_model(asset_item_id=1, url="https://example.com/1"),
            self._make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)
        browser = object()
        opened = []

        @contextmanager
        def fake_open_browser():
            opened.append(True)
            yield browser

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        with patch.object(service, "_query_by_asset_ids", return_value=links):
            with patch.object(service, "_open_screenshot_browser", side_effect=fake_open_browser):
                with patch.object(service, "_capture_screenshot_with_browser", return_value=b"png") as capture:
                    with patch.object(service, "_save_screenshot", return_value="assets/link/screen.png"):
                        results = service.sync_screenshots(asset_ids=[1, 2])

        assert opened == [True]
        assert capture.call_count == 2
        assert all(result.status == "synced" for result in results)

    def test_sync_screenshots_uses_bounded_parallel_capture_snapshots(
        self,
        tmp_path,
        monkeypatch,
    ):
        links = [
            self._make_link_model(asset_item_id=1, url="https://example.com/1"),
            self._make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)
        seen_inputs = []

        def fake_parallel_capture(items, *, parallelism):
            seen_inputs.extend((item.asset_id, item.url) for item in items)
            assert parallelism == 2
            return [ParallelOutcome(value=f"png:{item.url}".encode()) for item in items]

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_parallelism",
            2,
        )
        with patch.object(service, "_query_by_asset_ids", return_value=links):
            with patch.object(service, "_open_screenshot_browser") as open_browser:
                with patch.object(
                    service,
                    "_capture_screenshot_inputs_parallel",
                    side_effect=fake_parallel_capture,
                ):
                    with patch.object(
                        service,
                        "_save_screenshot",
                        side_effect=lambda link, _: f"assets/link/{link.asset_item_id}.png",
                    ):
                        results = service.sync_screenshots(asset_ids=[1, 2])

        open_browser.assert_not_called()
        assert seen_inputs == [
            (1, "https://example.com/1"),
            (2, "https://example.com/2"),
        ]
        assert [result.status for result in results] == ["synced", "synced"]
        assert [link.screenshot_storage_path for link in links] == [
            "assets/link/1.png",
            "assets/link/2.png",
        ]

    def test_sync_screenshots_parallel_capture_preserves_order_and_failure_state(
        self,
        tmp_path,
        monkeypatch,
    ):
        links = [
            self._make_link_model(asset_item_id=1, url="https://example.com/1"),
            self._make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)

        def fake_parallel_capture(items, *, parallelism):
            assert parallelism == 2
            assert [(item.asset_id, item.url) for item in items] == [
                (1, "https://example.com/1"),
                (2, "https://example.com/2"),
            ]
            return [
                ParallelOutcome(error=ValueError("blocked")),
                ParallelOutcome(value=b"png"),
            ]

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_parallelism",
            2,
        )
        with patch.object(service, "_query_by_asset_ids", return_value=links):
            with patch.object(
                service,
                "_capture_screenshot_inputs_parallel",
                side_effect=fake_parallel_capture,
            ):
                with patch.object(
                    service,
                    "_save_screenshot",
                    side_effect=lambda link, _: f"assets/link/{link.asset_item_id}.png",
                ):
                    results = service.sync_screenshots(asset_ids=[1, 2])

        assert [result.status for result in results] == ["failed", "synced"]
        assert links[0].screenshot_sync_status == ScreenshotSyncStatus.FAILED
        assert links[0].screenshot_retry_count == 1
        assert links[1].screenshot_sync_status == ScreenshotSyncStatus.SYNCED
        assert links[1].screenshot_retry_count == 0
        assert session.rollback.call_count == 1
        assert session.commit.call_count == 2

    def test_sync_screenshots_does_not_open_browser_when_all_items_skip(
        self,
        tmp_path,
        monkeypatch,
    ):
        links = [
            self._make_link_model(
                asset_item_id=1,
                screenshot_sync_status=ScreenshotSyncStatus.MANUAL,
            )
        ]
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        with patch.object(service, "_query_by_asset_ids", return_value=links):
            with patch.object(service, "_open_screenshot_browser") as open_browser:
                results = service.sync_screenshots(asset_ids=[1])

        open_browser.assert_not_called()
        assert results[0].status == "skipped_manual"

    def test_sync_screenshot_failed_on_capture_error(self, tmp_path):
        asset = self._make_asset_with_link()
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config"
        ) as mock_cfg:
            mock_cfg.assets.screenshot_enabled = True
            with patch.object(service, "_capture_screenshot", return_value=None):
                result = service.sync_screenshot(1)

        assert result.status == "failed"
        assert asset.link.screenshot_sync_status == ScreenshotSyncStatus.FAILED
        assert asset.link.screenshot_attempted_at is not None
        assert asset.link.screenshot_retry_count == 1

    def test_capture_screenshot_raises_without_playwright(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )

        with patch.dict("sys.modules", {"playwright": None, "playwright.sync_api": None}):
            with patch("builtins.__import__", side_effect=ImportError("No playwright")):
                with pytest.raises((RuntimeError, ImportError)):
                    service._capture_screenshot("https://example.com")

    def test_capture_screenshot_rejects_private_network_before_playwright_import(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        with pytest.raises(ValueError, match="non-public"):
            service._capture_screenshot("http://127.0.0.1/admin")

    def test_should_allow_screenshot_request_allows_public_document(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )

        assert service._should_allow_screenshot_request("https://example.com", "document") is True

    def test_should_allow_screenshot_request_blocks_private_subresource(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        assert service._should_allow_screenshot_request("http://127.0.0.1/secret", "image") is False

    def test_should_allow_screenshot_request_blocks_configured_resource_type(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        assert service._should_allow_screenshot_request("https://example.com/font.woff2", "font") is False

    def test_handle_screenshot_route_fulfills_allowed_request_with_guarded_fetch(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        response = _FakeScreenshotResponse(
            headers={
                "content-type": "text/html; charset=utf-8",
                "content-encoding": "gzip",
                "content-length": "123",
            },
            chunks=[b"<html>ok</html>"],
        )
        client = _FakeScreenshotClient(response)
        route = Mock()
        request = Mock(
            url="https://example.com/page",
            resource_type="document",
            method="GET",
            headers={
                "accept": "text/html",
                "cookie": "session=secret",
                "user-agent": "test-browser",
            },
        )

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.build_guarded_httpx_client",
            return_value=client,
        ) as build_client:
            service._handle_screenshot_route(route, request)

        build_client.assert_called_once()
        assert client.calls == [
            (
                "GET",
                "https://example.com/page",
                {"accept": "text/html", "user-agent": "test-browser"},
            )
        ]
        route.fulfill.assert_called_once_with(
            status=200,
            headers={"content-type": "text/html; charset=utf-8"},
            body=b"<html>ok</html>",
        )
        route.abort.assert_not_called()
        route.continue_.assert_not_called()

    def test_handle_screenshot_route_aborts_after_outbound_fetch_limit(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        response = _FakeScreenshotResponse(chunks=[b"<html>ok</html>"])
        client = _FakeScreenshotClient(response)
        first_route = Mock()
        second_route = Mock()
        request = Mock(
            url="https://example.com/page",
            resource_type="document",
            method="GET",
            headers={},
        )
        fetch_budget = _OutboundFetchBudget(1)

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.build_guarded_httpx_client",
            return_value=client,
        ):
            service._handle_screenshot_route(
                first_route,
                request,
                fetch_budget=fetch_budget,
            )
            service._handle_screenshot_route(
                second_route,
                request,
                fetch_budget=fetch_budget,
            )

        first_route.fulfill.assert_called_once()
        first_route.abort.assert_not_called()
        second_route.abort.assert_called_once()
        second_route.fulfill.assert_not_called()
        assert len(client.calls) == 1

    @pytest.mark.asyncio
    async def test_handle_screenshot_route_async_aborts_after_outbound_fetch_limit(
        self,
        monkeypatch,
    ):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        route = AsyncMock()
        request = Mock(
            url="https://example.com/page",
            resource_type="document",
            method="GET",
            headers={},
        )

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.build_guarded_async_httpx_client"
        ) as build_client:
            await service._handle_screenshot_route_async(
                route,
                request,
                fetch_budget=_OutboundFetchBudget(0),
            )

        route.abort.assert_awaited_once()
        route.fulfill.assert_not_called()
        build_client.assert_not_called()

    def test_screenshot_fetch_budget_counts_only_allowed_requests(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        budget = _OutboundFetchBudget(1)

        assert (
            service._should_allow_screenshot_request(
                "https://example.com/font.woff2",
                "font",
                fetch_budget=budget,
            )
            is False
        )
        assert budget.used == 0
        assert (
            service._should_allow_screenshot_request(
                "https://example.com",
                "document",
                fetch_budget=budget,
            )
            is True
        )
        assert budget.used == 1
        assert (
            service._should_allow_screenshot_request(
                "https://example.com/style.css",
                "stylesheet",
                fetch_budget=budget,
            )
            is False
        )
        assert budget.used == 1

    def test_screenshot_fetch_budget_exhaustion_skips_url_resolution(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        def fail_getaddrinfo(*args, **kwargs):
            raise AssertionError("DNS resolution should not run after budget exhaustion")

        monkeypatch.setattr(socket, "getaddrinfo", fail_getaddrinfo)

        assert (
            service._should_allow_screenshot_request(
                "https://example.com/style.css",
                "stylesheet",
                fetch_budget=_OutboundFetchBudget(0),
            )
            is False
        )

    def test_handle_screenshot_route_aborts_blocked_request(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        route = Mock()
        request = Mock(
            url="http://127.0.0.1/admin",
            resource_type="document",
            method="GET",
            headers={},
        )

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.build_guarded_httpx_client"
        ) as build_client:
            service._handle_screenshot_route(route, request)

        route.abort.assert_called_once()
        route.fulfill.assert_not_called()
        route.continue_.assert_not_called()
        build_client.assert_not_called()

    def test_fulfill_screenshot_route_aborts_unsupported_methods(self, monkeypatch):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        route = Mock()
        request = Mock(
            url="https://example.com/form",
            resource_type="document",
            method="POST",
            headers={},
        )

        service._handle_screenshot_route(route, request)

        route.abort.assert_called_once()
        route.fulfill.assert_not_called()
        route.continue_.assert_not_called()

    def test_read_screenshot_route_body_enforces_max_size(self):
        response = _FakeScreenshotResponse(chunks=[b"abc", b"def"])

        with pytest.raises(ValueError, match="exceeds max size"):
            LinkScreenshotSyncService._read_screenshot_route_body(response, max_bytes=5)

    def test_sync_screenshots_mode_new_filters_correctly(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        query_mock = MagicMock()
        query_mock.options.return_value = query_mock
        query_mock.filter.return_value = query_mock
        query_mock.limit.return_value = query_mock
        query_mock.all.return_value = []
        session.query.return_value = query_mock

        service.sync_screenshots(mode="new", limit=5)

        session.query.assert_called_once_with(AssetItemLinkModel)
        query_mock.filter.assert_called_once()
        query_mock.limit.assert_called_once_with(5)

    def test_sync_screenshots_invalid_mode_raises(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        with pytest.raises(ValueError, match="Invalid mode"):
            service._query_sync_candidates(mode="bogus")
