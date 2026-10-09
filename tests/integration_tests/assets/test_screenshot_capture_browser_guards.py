"""Browser-level tests for screenshot capture egress guards."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from fast_domain.assets.services.screenshot_capture_client import (
    PlaywrightScreenshotCaptureClient,
)
from fast_domain.config import config
from fast_domain.egress import httpx_client, url_guard


def _has_installed_chromium() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            return Path(playwright.chromium.executable_path).is_file()
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _has_installed_chromium(), reason="Playwright Chromium is not installed"
)


class _FixtureRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._respond()

    def do_HEAD(self):
        self._respond(head_only=True)

    def _respond(self, *, head_only: bool = False):
        path = urlsplit(self.path).path
        with self.server.request_lock:
            self.server.requests.append(path)
        status, headers, body = self.server.responses.get(
            path, (404, {"Content-Type": "text/plain"}, b"not found")
        )
        slow_chunks = self.server.slow_responses.get(path)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if slow_chunks:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            if slow_chunks:
                try:
                    for chunk in slow_chunks:
                        self.wfile.write(f"{len(chunk):X}\r\n".encode())
                        self.wfile.write(chunk + b"\r\n")
                        self.wfile.flush()
                        time.sleep(self.server.slow_chunk_delay)
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionAbortedError):
                    return
            else:
                self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def http_server_factory():
    servers = []

    def start_server():
        server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureRequestHandler)
        server.daemon_threads = True
        server.request_lock = threading.Lock()
        server.requests = []
        server.responses = {}
        server.slow_responses = {}
        server.slow_chunk_delay = 0.05
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return server

    yield start_server

    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
def public_server(http_server_factory):
    return http_server_factory()


@pytest.fixture
def public_origin(monkeypatch, public_server):
    monkeypatch.setattr(config.assets, "external_fetch_allowed_hosts", None)
    monkeypatch.setattr(config.assets, "external_fetch_allow_private_networks", False)
    monkeypatch.setattr(config.assets, "screenshot_timeout_seconds", 3)

    validate_resolve = url_guard.resolve_external_fetch_ip
    connect_resolve = httpx_client.resolve_external_fetch_ip

    def resolve_public_host(hostname, *, port, scheme, allow_private_networks=False):
        if hostname == "public.test":
            return "93.184.216.34"
        return validate_resolve(
            hostname,
            port=port,
            scheme=scheme,
            allow_private_networks=allow_private_networks,
        )

    def connect_to_fixture(hostname, *, port, scheme, allow_private_networks=False):
        if hostname == "public.test":
            return "127.0.0.1"
        return connect_resolve(
            hostname,
            port=port,
            scheme=scheme,
            allow_private_networks=allow_private_networks,
        )

    # The synthetic public origin resolves to the loopback fixture; no external
    # host is contacted by the browser or by the guarded HTTP client.
    monkeypatch.setattr(url_guard, "resolve_external_fetch_ip", resolve_public_host)
    monkeypatch.setattr(httpx_client, "resolve_external_fetch_ip", connect_to_fixture)
    return f"http://public.test:{public_server.server_port}"


@pytest.fixture
def sync_browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


class _RecordingScreenshotCaptureClient(PlaywrightScreenshotCaptureClient):
    def __init__(self):
        self.http_route_urls = []
        self.websocket_route_count = 0

    def _handle_route(self, route, request):
        self.http_route_urls.append(request.url)
        super()._handle_route(route, request)

    async def _handle_route_async(self, route, request):
        self.http_route_urls.append(request.url)
        await super()._handle_route_async(route, request)

    def _block_web_socket(self, web_socket):
        self.websocket_route_count += 1
        super()._block_web_socket(web_socket)


async def _capture_async(client, url):
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            return await client._capture_async(url, browser)
        finally:
            await browser.close()


def _run_async(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coroutine).result()


def _set_redirect(server, path, status, location):
    server.responses[path] = (status, {"Location": location}, b"")


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_sync_navigation_redirects_are_fetched_inside_guard(sync_browser, public_server, public_origin, status):
    final_path = f"/final/{status}"
    _set_redirect(public_server, f"/redirect/{status}", status, final_path)
    public_server.responses[final_path] = (
        200,
        {"Content-Type": "text/html"},
        b"<html><body>final</body></html>",
    )

    result = _RecordingScreenshotCaptureClient().capture(
        f"{public_origin}/redirect/{status}", browser=sync_browser
    )

    assert result
    assert public_server.requests == [f"/redirect/{status}", final_path]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_async_navigation_redirects_are_fetched_inside_guard(
    public_server, public_origin, status
):
    final_path = f"/final/{status}"
    _set_redirect(public_server, f"/redirect/{status}", status, final_path)
    public_server.responses[final_path] = (
        200,
        {"Content-Type": "text/html"},
        b"<html><body>final</body></html>",
    )

    result = _run_async(
        _capture_async(
            _RecordingScreenshotCaptureClient(), f"{public_origin}/redirect/{status}"
        )
    )

    assert result
    assert public_server.requests == [f"/redirect/{status}", final_path]


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_redirected_page_resolves_relative_subresources_from_original_url(
    sync_browser, http_server_factory, public_server, public_origin, monkeypatch, mode
):
    monkeypatch.setattr(config.assets, "screenshot_blocked_resource_types", [])
    _set_redirect(
        public_server,
        "/relative/start.html",
        302,
        "/redirected/folder/index.html",
    )
    public_server.responses["/redirected/folder/index.html"] = (
        200,
        {"Content-Type": "text/html"},
        b'<html><body><img src="pixel.png"></body></html>',
    )
    public_server.responses["/relative/pixel.png"] = (
        200,
        {"Content-Type": "image/png"},
        b"pixel",
    )
    private_server = http_server_factory()
    private_server.responses["/pixel.png"] = (
        200,
        {"Content-Type": "image/png"},
        b"pixel",
    )

    if mode == "sync":
        result = _RecordingScreenshotCaptureClient().capture(
            f"{public_origin}/relative/start.html", browser=sync_browser
        )
    else:
        result = _run_async(
            _capture_async(
                _RecordingScreenshotCaptureClient(),
                f"{public_origin}/relative/start.html",
            )
        )

    assert result
    assert "/relative/pixel.png" in public_server.requests
    assert "/redirected/folder/pixel.png" not in public_server.requests
    assert private_server.requests == []


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_redirect_loop_stops_before_repeating_a_url(
    sync_browser, public_server, public_origin, mode
):
    _set_redirect(public_server, "/loop-a", 301, "/loop-b")
    _set_redirect(public_server, "/loop-b", 302, "/loop-a")
    client = _RecordingScreenshotCaptureClient()

    if mode == "sync":
        result = client.capture(f"{public_origin}/loop-a", browser=sync_browser)
    else:
        result = _run_async(_capture_async(client, f"{public_origin}/loop-a"))

    assert result is None
    assert public_server.requests == ["/loop-a", "/loop-b"]


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_redirect_limit_is_enforced_inside_guard(
    sync_browser, public_server, public_origin, monkeypatch, mode
):
    monkeypatch.setattr(config.assets, "external_fetch_max_redirects", 2)
    _set_redirect(public_server, "/cap-1", 302, "/cap-2")
    _set_redirect(public_server, "/cap-2", 302, "/cap-3")
    _set_redirect(public_server, "/cap-3", 302, "/cap-4")
    client = _RecordingScreenshotCaptureClient()

    if mode == "sync":
        result = client.capture(f"{public_origin}/cap-1", browser=sync_browser)
    else:
        result = _run_async(_capture_async(client, f"{public_origin}/cap-1"))

    assert result is None
    assert public_server.requests == ["/cap-1", "/cap-2", "/cap-3"]


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_navigation_redirect_to_private_host_is_blocked(
    sync_browser, http_server_factory, public_server, public_origin, mode
):
    private_server = http_server_factory()
    private_server.responses["/private"] = (
        200,
        {"Content-Type": "text/html"},
        b"<html><body>private</body></html>",
    )
    _set_redirect(
        public_server,
        "/to-private",
        302,
        f"http://127.0.0.1:{private_server.server_port}/private",
    )
    client = _RecordingScreenshotCaptureClient()

    if mode == "sync":
        result = client.capture(f"{public_origin}/to-private", browser=sync_browser)
    else:
        result = _run_async(_capture_async(client, f"{public_origin}/to-private"))

    assert result is None
    assert private_server.requests == []


def test_async_navigation_timeout_fires_while_guarded_route_body_is_slow(
    public_server,
    public_origin,
    monkeypatch,
    caplog,
):
    monkeypatch.setattr(config.assets, "external_fetch_deadline_seconds", 2.0)
    monkeypatch.setattr(config.assets, "screenshot_timeout_seconds", 0.2)
    public_server.slow_responses["/slow"] = [b"<html><body>", *(b"x" for _ in range(20))]
    started = time.monotonic()

    result = _run_async(
        _capture_async(PlaywrightScreenshotCaptureClient(), f"{public_origin}/slow")
    )

    assert result is None
    assert "/slow" in public_server.requests
    assert "Page.goto: Timeout 200ms exceeded" in caplog.text
    assert time.monotonic() - started < 2.0


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_redirect_allowlist_violation_is_blocked(
    sync_browser, http_server_factory, public_server, public_origin, monkeypatch, mode
):
    private_server = http_server_factory()
    private_server.responses["/disallowed"] = (
        200,
        {"Content-Type": "text/html"},
        b"<html><body>disallowed</body></html>",
    )
    monkeypatch.setattr(config.assets, "external_fetch_allowed_hosts", ["public.test"])
    monkeypatch.setattr(config.assets, "external_fetch_allow_private_networks", True)
    _set_redirect(
        public_server,
        "/to-disallowed",
        302,
        f"http://127.0.0.1:{private_server.server_port}/disallowed",
    )
    client = _RecordingScreenshotCaptureClient()

    if mode == "sync":
        result = client.capture(f"{public_origin}/to-disallowed", browser=sync_browser)
    else:
        result = _run_async(
            _capture_async(client, f"{public_origin}/to-disallowed")
        )

    assert result is None
    assert private_server.requests == []


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_subresource_redirect_to_private_host_is_blocked(
    sync_browser, http_server_factory, public_server, public_origin, monkeypatch, mode
):
    monkeypatch.setattr(config.assets, "screenshot_blocked_resource_types", [])
    private_server = http_server_factory()
    private_server.responses["/image"] = (
        200,
        {"Content-Type": "image/png"},
        b"pixel",
    )
    public_server.responses["/page"] = (
        200,
        {"Content-Type": "text/html"},
        b'<html><body><img src="/image"></body></html>',
    )
    _set_redirect(
        public_server,
        "/image",
        302,
        f"http://127.0.0.1:{private_server.server_port}/image",
    )

    if mode == "sync":
        result = _RecordingScreenshotCaptureClient().capture(
            f"{public_origin}/page", browser=sync_browser
        )
    else:
        result = _run_async(
            _capture_async(_RecordingScreenshotCaptureClient(), f"{public_origin}/page")
        )

    assert result
    assert private_server.requests == []


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_popup_first_request_to_private_host_is_guarded(
    sync_browser, http_server_factory, public_server, public_origin, monkeypatch, mode
):
    private_server = http_server_factory()
    private_server.responses["/popup"] = (
        200,
        {"Content-Type": "text/html"},
        b"<html><body>private popup</body></html>",
    )
    monkeypatch.setattr(config.assets, "screenshot_java_script_enabled", True)
    public_server.responses["/open-private"] = (
        200,
        {"Content-Type": "text/html"},
        (
            "<html><body><script>window.open('http://127.0.0.1:"
            f"{private_server.server_port}/popup')</script></body></html>"
        ).encode(),
    )
    client = _RecordingScreenshotCaptureClient()

    if mode == "sync":
        result = client.capture(f"{public_origin}/open-private", browser=sync_browser)
    else:
        result = _run_async(_capture_async(client, f"{public_origin}/open-private"))

    assert result
    assert any(url.endswith("/popup") for url in client.http_route_urls)
    assert private_server.requests == []


@pytest.fixture
def tcp_probe():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(0.1)
    stop = threading.Event()
    accepted = []
    lock = threading.Lock()

    def accept_connections():
        while not stop.is_set():
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with lock:
                accepted.append(True)
            connection.close()

    thread = threading.Thread(target=accept_connections, daemon=True)
    thread.start()
    yield listener.getsockname()[1], accepted, lock
    stop.set()
    listener.close()
    thread.join(timeout=2)


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_popup_websocket_is_blocked_at_context_level(
    sync_browser, public_server, public_origin, monkeypatch, tcp_probe, mode
):
    port, accepted, lock = tcp_probe
    monkeypatch.setattr(config.assets, "screenshot_java_script_enabled", True)
    public_server.responses["/open-websocket-popup"] = (
        200,
        {"Content-Type": "text/html"},
        b"<html><body><script>window.open('/websocket-popup')</script></body></html>",
    )
    public_server.responses["/websocket-popup"] = (
        200,
        {"Content-Type": "text/html"},
        (
            "<html><body><script>new WebSocket('ws://127.0.0.1:"
            f"{port}/socket')</script></body></html>"
        ).encode(),
    )
    client = _RecordingScreenshotCaptureClient()

    if mode == "sync":
        result = client.capture(
            f"{public_origin}/open-websocket-popup", browser=sync_browser
        )
    else:
        result = _run_async(
            _capture_async(client, f"{public_origin}/open-websocket-popup")
        )

    deadline = time.monotonic() + 1
    while client.websocket_route_count == 0 and time.monotonic() < deadline:
        time.sleep(0.01)

    assert result
    assert client.websocket_route_count == 1
    with lock:
        assert accepted == []
