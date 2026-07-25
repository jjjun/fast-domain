"""Tests for Playwright screenshot capture policy."""

import asyncio
from unittest.mock import Mock

from fast_domain.assets.services.screenshot_capture_client import (
    _CHROMIUM_NETWORK_HARDENING_ARGS,
    PlaywrightScreenshotCaptureClient,
)


class _FakeContext:
    def __init__(self):
        self.page = Mock()
        self.page.screenshot.return_value = b"png"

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


def test_capture_blocks_websockets_and_disables_javascript_by_default(monkeypatch):
    client = PlaywrightScreenshotCaptureClient()
    browser = _FakeBrowser()
    monkeypatch.setattr(client, "_validate_url", lambda url: url)

    assert client.capture_with_browser("https://example.com", browser) == b"png"

    assert browser.context_options["java_script_enabled"] is False
    browser.context.page.route_web_socket.assert_called_once()
    handler = browser.context.page.route_web_socket.call_args.args[1]
    web_socket = Mock()
    handler(web_socket)
    web_socket.close.assert_called_once()


def test_chromium_network_hardening_disables_webrtc_quic_and_direct_udp():
    assert "--disable-quic" in _CHROMIUM_NETWORK_HARDENING_ARGS
    assert "--disable-webrtc" in _CHROMIUM_NETWORK_HARDENING_ARGS
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in _CHROMIUM_NETWORK_HARDENING_ARGS


def test_async_websocket_handler_closes_every_socket():
    client = PlaywrightScreenshotCaptureClient()
    web_socket = Mock()
    web_socket.close.return_value = asyncio.sleep(0)

    asyncio.run(client._abort_web_socket_async(web_socket))

    web_socket.close.assert_called_once()
