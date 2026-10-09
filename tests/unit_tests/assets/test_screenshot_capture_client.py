"""Tests for Playwright screenshot capture policy."""

from unittest.mock import Mock

from fast_domain.assets.services.screenshot_capture_client import (
    _CHROMIUM_NETWORK_HARDENING_ARGS,
    PlaywrightScreenshotCaptureClient,
)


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
