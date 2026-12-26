"""Tests for LinkScreenshotSyncService."""

import socket
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    ScreenshotSyncStatus,
)
from fast_domain.assets.services.bounded_parallel import ParallelOutcome
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from tests.fixtures.assets import make_asset_with_link, make_link_model


class _InjectedCaptureClient:
    def __init__(self):
        self.inputs = []

    def capture(self, url, *, browser=None):
        self.inputs.append((url, browser))
        return b"png"

    def capture_parallel(self, inputs, *, parallelism):
        return [ParallelOutcome(value=b"png") for _ in inputs]

    def capture_with_browser(self, url, browser):
        return self.capture(url, browser=browser)

    @contextmanager
    def open_browser(self):
        yield object()


class TestLinkScreenshotSyncService:
    """Unit tests for LinkScreenshotSyncService."""



    def test_sync_screenshot_not_found(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = None
        service.asset_repo = repo_mock

        result = service.sync_screenshot(999)
        assert result.status == "not_found"

    def test_sync_screenshots_reports_not_found_for_missing_explicit_ids(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        with patch.object(service, "_query_by_asset_ids", return_value=[]):
            with patch(
                "fast_domain.assets.services.link_screenshot_sync_service.find_soft_deleted_asset_ids",
                return_value=set(),
            ):
                results = service.sync_screenshots(asset_ids=[999])

        assert [(result.asset_id, result.status) for result in results] == [
            (999, "not_found")
        ]

    def test_sync_screenshots_balanced_uses_batch_parallel_capture(
        self,
        tmp_path,
        monkeypatch,
    ):
        links = [
            make_link_model(asset_item_id=1, url="https://example.com/1"),
            make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)
        balanced_calls = []
        captured_inputs = []

        def fake_fetch_balanced(*, new_fn, stale_fn, limit):
            balanced_calls.append((new_fn(1), stale_fn(1), limit))
            return [links[0], links[1]]

        def fake_parallel_capture(inputs, *, parallelism):
            captured_inputs.extend((item.asset_id, item.url) for item in inputs)
            assert parallelism == 2
            return [ParallelOutcome(value=b"png") for _ in inputs]

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_parallelism",
            2,
        )
        monkeypatch.setattr("fast_domain.utils.fetch.fetch_balanced", fake_fetch_balanced)
        with patch.object(
            service,
            "_query_sync_candidates",
            side_effect=lambda *, mode, limit: [links[0] if mode == "new" else links[1]],
        ):
            with patch.object(
                    service,
                    "_capture_screenshot_inputs_parallel",
                    side_effect=fake_parallel_capture,
                ):
                    with patch.object(service, "_capture_screenshot", return_value=b"png"):
                        with patch.object(
                            service,
                            "_save_screenshot",
                            side_effect=lambda link, _: f"assets/link/{link.asset_item_id}.png",
                        ):
                            results = service.sync_screenshots_balanced(limit=2)

        assert balanced_calls == [([links[0]], [links[1]], 2)]
        assert captured_inputs == [
            (1, "https://example.com/1"),
            (2, "https://example.com/2"),
        ]
        assert [result.status for result in results] == ["synced", "synced"]

    def test_sync_screenshot_uses_injected_capture_client(self, tmp_path):
        asset = make_asset_with_link()
        session = Mock()
        capture_client = _InjectedCaptureClient()
        service = LinkScreenshotSyncService(
            session=session,
            upload_root=tmp_path,
            capture_client=capture_client,
        )
        repo_mock = Mock()
        repo_mock.get_by_id.return_value = asset
        service.asset_repo = repo_mock

        with patch(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config"
        ) as mock_cfg:
            mock_cfg.assets.screenshot_enabled = True
            with patch.object(service, "_save_screenshot", return_value="assets/link/screen.png"):
                result = service.sync_screenshot(1)

        assert result.status == "synced"
        assert capture_client.inputs == [("https://example.com", None)]

    def test_sync_screenshot_skips_manual_without_force(self):
        asset = make_asset_with_link(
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
        asset = make_asset_with_link()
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
        asset = make_asset_with_link(link_kwargs={"url": ""})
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
        asset = make_asset_with_link()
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

    def test_sync_screenshots_uses_one_async_capture_batch_by_default(self, tmp_path, monkeypatch):
        links = [
            make_link_model(asset_item_id=1, url="https://example.com/1"),
            make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=tmp_path)
        captured_inputs = []

        def fake_parallel_capture(inputs, *, parallelism):
            captured_inputs.extend((item.asset_id, item.url) for item in inputs)
            assert parallelism == 1
            return [ParallelOutcome(value=b"png") for _ in inputs]

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        with patch.object(service, "_query_by_asset_ids", return_value=links):
            with patch.object(
                service,
                "_capture_screenshot_inputs_parallel",
                side_effect=fake_parallel_capture,
            ) as capture:
                with patch.object(service, "_save_screenshot", return_value="assets/link/screen.png"):
                    results = service.sync_screenshots(asset_ids=[1, 2])

        capture.assert_called_once()
        assert captured_inputs == [
            (1, "https://example.com/1"),
            (2, "https://example.com/2"),
        ]
        assert all(result.status == "synced" for result in results)

    def test_sync_screenshots_uses_bounded_parallel_capture_snapshots(
        self,
        tmp_path,
        monkeypatch,
    ):
        links = [
            make_link_model(asset_item_id=1, url="https://example.com/1"),
            make_link_model(asset_item_id=2, url="https://example.com/2"),
        ]
        session = Mock()
        capture_client = Mock()
        service = LinkScreenshotSyncService(
            session=session,
            upload_root=tmp_path,
            capture_client=capture_client,
        )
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

        # The batch reaches a browser only through the patched parallel capture.
        assert capture_client.mock_calls == []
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
            make_link_model(asset_item_id=1, url="https://example.com/1"),
            make_link_model(asset_item_id=2, url="https://example.com/2"),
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
        assert session.commit.call_count == 4

    def test_sync_screenshots_does_not_open_browser_when_all_items_skip(
        self,
        tmp_path,
        monkeypatch,
    ):
        links = [
            make_link_model(
                asset_item_id=1,
                screenshot_sync_status=ScreenshotSyncStatus.MANUAL,
            )
        ]
        session = Mock()
        capture_client = Mock()
        service = LinkScreenshotSyncService(
            session=session,
            upload_root=tmp_path,
            capture_client=capture_client,
        )

        monkeypatch.setattr(
            "fast_domain.assets.services.link_screenshot_sync_service.fast_domain_config.assets.screenshot_enabled",
            True,
        )
        with patch.object(service, "_query_by_asset_ids", return_value=links):
            results = service.sync_screenshots(asset_ids=[1])

        # The capture client is the only way to a browser.
        assert capture_client.mock_calls == []
        assert results[0].status == "skipped_manual"

    def test_sync_screenshot_failed_on_capture_error(self, tmp_path):
        asset = make_asset_with_link()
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

    def test_sync_screenshots_mode_new_filters_correctly(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        query_mock = MagicMock()
        query_mock.join.return_value = query_mock
        query_mock.options.return_value = query_mock
        query_mock.filter.return_value = query_mock
        query_mock.order_by.return_value = query_mock
        query_mock.limit.return_value = query_mock
        query_mock.all.return_value = []
        session.query.return_value = query_mock

        service.sync_screenshots(mode="new", limit=5)

        session.query.assert_called_once_with(AssetItemLinkModel)
        query_mock.join.assert_called_once()
        assert query_mock.filter.call_count == 2
        query_mock.limit.assert_called_once_with(5)

    def test_sync_screenshots_invalid_mode_raises(self):
        session = Mock()
        service = LinkScreenshotSyncService(session=session, upload_root=Path("/tmp"))

        with pytest.raises(ValueError, match="Invalid mode"):
            service._query_sync_candidates(mode="bogus")
