"""Tests for Playwright screenshot capture policy."""

from unittest.mock import Mock, patch

import pytest

from fast_domain.assets.services import screenshot_capture_client as capture_module
from fast_domain.assets.services.screenshot_capture_client import (
    _CHROMIUM_NETWORK_HARDENING_ARGS,
    PlaywrightScreenshotCaptureClient,
)
from fast_domain.config import config


class _FakeContext:
    def __init__(self):
        self.page = Mock()
        self.page.screenshot.return_value = b"png"
        self.route = Mock()
        self.route_web_socket = Mock()

    def new_page(self):
        return self.page

    def close(self):
        pass


class _FakeBrowser:
    def __init__(self):
        self.context = _FakeContext()
        self.context_options = None

    def new_context(self, **kwargs):
        self.context_options = kwargs
        return self.context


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
    """Stands in for the guarded httpx client and records what the guard sends."""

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


@pytest.fixture
def route_guard_policy(monkeypatch):
    """Pin the settings the route guard reads to the public-only defaults."""
    monkeypatch.setattr(config.assets, "external_fetch_allow_private_networks", False)
    monkeypatch.setattr(config.assets, "external_fetch_allowed_hosts", None)
    monkeypatch.setattr(
        config.assets, "screenshot_blocked_resource_types", ["media", "font"]
    )


def test_capture_registers_context_websocket_guard_and_disables_javascript_by_default(monkeypatch):
    client = PlaywrightScreenshotCaptureClient()
    browser = _FakeBrowser()
    monkeypatch.setattr(client, "_validate_url", lambda url: url)

    assert client.capture_with_browser("https://example.com", browser) == b"png"

    assert browser.context_options["java_script_enabled"] is False
    browser.context.route.assert_called_once()
    browser.context.route_web_socket.assert_called_once()
    handler = browser.context.route_web_socket.call_args.args[1]
    web_socket = Mock()
    handler(web_socket)
    web_socket.connect_to_server.assert_not_called()


def test_capture_logs_redacted_url_userinfo(monkeypatch, caplog):
    client = PlaywrightScreenshotCaptureClient()
    browser = _FakeBrowser()
    monkeypatch.setattr(client, "_validate_url", lambda url: url)
    browser.context.page.goto.side_effect = RuntimeError("navigation failed")

    assert (
        client.capture_with_browser("https://user:secret@example.com/private", browser)
        is None
    )

    assert "secret" not in caplog.text
    assert "user:[REDACTED]@example.com/private" in caplog.text


def test_chromium_network_hardening_disables_webrtc_quic_and_direct_udp():
    assert "--disable-quic" in _CHROMIUM_NETWORK_HARDENING_ARGS
    assert "--disable-webrtc" in _CHROMIUM_NETWORK_HARDENING_ARGS
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in _CHROMIUM_NETWORK_HARDENING_ARGS


def test_should_allow_request_allows_public_document(
    route_guard_policy, fake_public_dns
):
    client = PlaywrightScreenshotCaptureClient()

    assert client._should_allow_request("https://example.com", "document") is True


def test_should_allow_request_blocks_private_subresource(route_guard_policy):
    client = PlaywrightScreenshotCaptureClient()

    # "image" is not a blocked resource type, so only the URL guard can refuse it.
    assert client._should_allow_request("http://127.0.0.1/secret", "image") is False


def test_should_allow_request_blocks_configured_resource_type(
    route_guard_policy, fake_public_dns
):
    client = PlaywrightScreenshotCaptureClient()
    url = "https://example.com/font.woff2"

    assert client._should_allow_request(url, "font") is False
    # The same public URL passes as another type: the refusal comes from the type.
    assert client._should_allow_request(url, "image") is True


@pytest.mark.parametrize("resource_type", ["font", "media"])
def test_should_allow_request_blocks_default_resource_types(
    resource_type, fake_public_dns
):
    # No route_guard_policy: screenshot_blocked_resource_types keeps the value
    # AssetConfig gives it, so this fails when the default stops blocking the type.
    client = PlaywrightScreenshotCaptureClient()
    url = "https://example.com/resource"

    assert client._should_allow_request(url, resource_type) is False
    # The same public URL passes as a document: the refusal comes from the list.
    assert client._should_allow_request(url, "document") is True


def test_handle_route_fulfills_allowed_request_with_guarded_fetch(
    route_guard_policy, fake_public_dns
):
    client = PlaywrightScreenshotCaptureClient()
    response = _FakeScreenshotResponse(
        headers={
            "content-type": "text/html; charset=utf-8",
            "content-encoding": "gzip",
            "content-length": "123",
        },
        chunks=[b"<html>ok</html>"],
    )
    guarded_client = _FakeScreenshotClient(response)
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

    with patch.object(
        capture_module,
        "build_guarded_httpx_client",
        return_value=guarded_client,
    ) as build_client:
        client._handle_route(route, request)

    build_client.assert_called_once()
    assert guarded_client.calls == [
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


def test_handle_route_aborts_blocked_request(route_guard_policy):
    client = PlaywrightScreenshotCaptureClient()
    route = Mock()
    request = Mock(
        url="http://127.0.0.1/admin",
        resource_type="document",
        method="GET",
        headers={},
    )

    with patch.object(capture_module, "build_guarded_httpx_client") as build_client:
        client._handle_route(route, request)

    route.abort.assert_called_once()
    route.fulfill.assert_not_called()
    route.continue_.assert_not_called()
    build_client.assert_not_called()


def test_handle_route_aborts_blocked_resource_type_without_fetch(
    route_guard_policy, fake_public_dns
):
    # _fulfill_route validates the URL again, so a private URL does not show
    # whether _handle_route asks _should_allow_request. A public URL with a
    # blocked resource type is refused by that check alone.
    client = PlaywrightScreenshotCaptureClient()
    route = Mock()
    request = Mock(
        url="https://example.com/font.woff2",
        resource_type="font",
        method="GET",
        headers={},
    )

    with patch.object(capture_module, "build_guarded_httpx_client") as build_client:
        client._handle_route(route, request)

    route.abort.assert_called_once()
    route.fulfill.assert_not_called()
    route.continue_.assert_not_called()
    build_client.assert_not_called()


def test_fulfill_route_aborts_unsupported_methods(route_guard_policy, fake_public_dns):
    client = PlaywrightScreenshotCaptureClient()
    route = Mock()
    request = Mock(
        url="https://example.com/form",
        resource_type="document",
        method="POST",
        headers={},
    )

    with patch.object(capture_module, "build_guarded_httpx_client") as build_client:
        client._handle_route(route, request)

    route.abort.assert_called_once()
    route.fulfill.assert_not_called()
    route.continue_.assert_not_called()
    build_client.assert_not_called()


def test_read_body_enforces_max_size():
    response = _FakeScreenshotResponse(chunks=[b"abc", b"def"])

    with pytest.raises(ValueError, match="exceeds max size"):
        PlaywrightScreenshotCaptureClient._read_body(response, max_bytes=5)
