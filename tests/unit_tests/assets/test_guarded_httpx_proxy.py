"""Egress-proxy behaviour of the guarded httpx transports.

The load-bearing property under test is that configuring a proxy routes every
guarded fetch through it *without* ever resolving or connecting to the target
host directly. Each end-to-end test therefore fails ``socket.getaddrinfo`` for
the target: if the guard ever tried to resolve it, the test breaks.
"""

from __future__ import annotations

import socket
import threading
from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS, EgressProfile
from fast_domain.egress.httpx_client import (
    _GuardedAsyncBackend,
    _GuardedSyncBackend,
    build_guarded_async_httpx_client,
    build_guarded_httpx_client,
)
from fast_domain.egress.proxy import (
    ProxyRequiredError,
    redact_proxy_url,
    resolve_egress_proxy,
)
from fast_domain.egress.url_guard import UnsafeExternalUrlError

# --------------------------------------------------------------------------
# resolve_egress_proxy
# --------------------------------------------------------------------------


def test_proxy_is_unset_by_default():
    assert resolve_egress_proxy(EgressProfile()) is None


def test_required_without_url_fails_closed():
    with pytest.raises(ProxyRequiredError, match="proxy is required"):
        resolve_egress_proxy(EgressProfile(proxy_required=True))


def test_blank_url_is_treated_as_unset():
    assert resolve_egress_proxy(EgressProfile(proxy_url="   ")) is None


def test_resolves_host_and_port():
    resolved = resolve_egress_proxy(EgressProfile(proxy_url="http://127.0.0.1:8888"))
    assert resolved is not None
    assert resolved.endpoint == ("127.0.0.1", 8888)
    assert resolved.server == "http://127.0.0.1:8888"


def test_ipv6_proxy_url_keeps_brackets_but_reports_bare_endpoint():
    # urlparse strips the brackets; httpcore needs them back in the URL but
    # hands the bare form to the network backend as the origin host.
    resolved = resolve_egress_proxy(EgressProfile(proxy_url="http://[::1]:8888"))
    assert resolved is not None
    assert resolved.server == "http://[::1]:8888"
    assert resolved.endpoint == ("::1", 8888)


def test_userinfo_becomes_proxy_authorization():
    # httpcore.Proxy silently drops userinfo embedded in the URL.
    resolved = resolve_egress_proxy(
        EgressProfile(proxy_url="http://user:p%40ss@127.0.0.1:8888")
    )
    assert resolved is not None
    assert resolved.username == "user"
    assert resolved.password == "p@ss"
    assert resolved.proxy.headers == [(b"Proxy-Authorization", b"Basic dXNlcjpwQHNz")]
    assert resolved.server == "http://127.0.0.1:8888"


@pytest.mark.parametrize(
    "url",
    ["socks5://127.0.0.1:1080", "socks5h://127.0.0.1:1080", "ftp://127.0.0.1", "nonsense"],
)
def test_unsupported_scheme_is_rejected(url):
    with pytest.raises(ProxyRequiredError, match="must be an http or https URL"):
        resolve_egress_proxy(EgressProfile(proxy_url=url))


# Every one of these is a shape that reaches the error path, so none of them
# may echo the secret. The scheme-less and unencoded forms are the realistic
# operator typos, and they are exactly the ones a "://"-anchored redaction
# would miss.
@pytest.mark.parametrize(
    "url",
    [
        "ftp://user:hunter2@127.0.0.1:8888",
        "user:hunter2@127.0.0.1:8888",  # scheme omitted
        "ftp://user:hunter2@extra@127.0.0.1:8888",  # unencoded '@' in password
        "ftp://user:hunter2/x@127.0.0.1:8888",  # unencoded '/' in password
        "//user:hunter2@127.0.0.1:8888",
    ],
)
def test_rejection_never_echoes_the_password(url):
    cfg = EgressProfile(proxy_url=url)
    with pytest.raises(ProxyRequiredError) as excinfo:
        resolve_egress_proxy(cfg)
    assert "hunter2" not in str(excinfo.value)
    assert "***@" in str(excinfo.value)


def test_redact_proxy_url():
    assert redact_proxy_url("http://user:secret@127.0.0.1:8888") == "http://***@127.0.0.1:8888"
    assert redact_proxy_url("http://127.0.0.1:8888") == "http://127.0.0.1:8888"
    # No scheme to anchor on.
    assert redact_proxy_url("user:secret@127.0.0.1:8888") == "***@127.0.0.1:8888"
    # Unencoded '@' inside the password: redact through to the last one.
    assert redact_proxy_url("http://user:se@cret@127.0.0.1:8888") == "http://***@127.0.0.1:8888"


def test_proxy_url_is_not_in_config_repr():
    cfg = EgressProfile(proxy_url="http://user:secret@127.0.0.1:8888")
    assert "secret" not in repr(cfg)


def test_resolved_proxy_repr_hides_credentials():
    # This object is a live local in every guarded client build, so it shows up
    # in any traceback rendered with frame locals.
    resolved = resolve_egress_proxy(
        EgressProfile(proxy_url="http://user:hunter2@127.0.0.1:8888")
    )
    assert "hunter2" not in repr(resolved)
    assert "user" not in repr(resolved)


def test_empty_username_still_sends_credentials():
    # A token-style proxy. Dropping the password would contact the proxy
    # unauthenticated and fail with an opaque 407.
    resolved = resolve_egress_proxy(
        EgressProfile(proxy_url="http://:hunter2@127.0.0.1:8888")
    )
    assert resolved is not None
    assert resolved.proxy.headers == [(b"Proxy-Authorization", b"Basic Omh1bnRlcjI=")]


def test_non_ascii_password_is_sent_as_utf8():
    # RFC 7617 allows UTF-8; httpcore rejects non-ASCII str credentials.
    resolved = resolve_egress_proxy(
        EgressProfile(proxy_url="http://user:p%C3%A4ss@127.0.0.1:8888")
    )
    assert resolved is not None
    assert resolved.password == "päss"
    assert resolved.proxy.headers == [(b"Proxy-Authorization", b"Basic dXNlcjpww6Rzcw==")]


def test_non_ascii_hostname_stays_on_the_error_contract():
    # httpcore raises TypeError, not ValueError, for non-ASCII URLs. Letting it
    # escape would defeat every `except ProxyRequiredError` guard.
    cfg = EgressProfile(proxy_url="http://proýxy.example:8080")
    with pytest.raises(ProxyRequiredError):
        resolve_egress_proxy(cfg)


# --------------------------------------------------------------------------
# backend exemption: only the exact configured endpoint skips the guard
# --------------------------------------------------------------------------


def _fake_addrinfo(ip: str):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]


def test_sync_backend_connects_to_proxy_without_resolving_it(monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("the proxy endpoint must not be resolved by the guard")

    monkeypatch.setattr(socket, "getaddrinfo", explode)
    backend = _GuardedSyncBackend(proxy_endpoint=("127.0.0.1", 8888))
    backend.backend = Mock()

    backend.connect_tcp("127.0.0.1", 8888, timeout=1.0)

    args, _ = backend.backend.connect_tcp.call_args
    assert args[:2] == ("127.0.0.1", 8888)


@pytest.mark.parametrize(
    ("host", "port"),
    [
        ("10.0.0.5", 443),  # a different private host
        ("127.0.0.1", 8889),  # the proxy host on a neighbouring port
    ],
)
def test_sync_backend_exemption_does_not_widen(monkeypatch, host, port):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: _fake_addrinfo(host))
    backend = _GuardedSyncBackend(proxy_endpoint=("127.0.0.1", 8888))
    backend.backend = Mock()

    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        backend.connect_tcp(host, port)


def test_sync_backend_without_proxy_is_unchanged(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: _fake_addrinfo("10.0.0.5"))
    backend = _GuardedSyncBackend()

    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        backend.connect_tcp("127.0.0.1", 8888)


@pytest.mark.asyncio
async def test_async_backend_connects_to_proxy_without_resolving_it(monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("the proxy endpoint must not be resolved by the guard")

    monkeypatch.setattr(socket, "getaddrinfo", explode)
    backend = _GuardedAsyncBackend(proxy_endpoint=("127.0.0.1", 8888))
    backend.backend = Mock()
    backend.backend.connect_tcp = AsyncMock(return_value=object())

    await backend.connect_tcp("127.0.0.1", 8888, timeout=1.0)

    args, _ = backend.backend.connect_tcp.call_args
    assert args[:2] == ("127.0.0.1", 8888)


@pytest.mark.asyncio
async def test_async_backend_exemption_does_not_widen(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: _fake_addrinfo("10.0.0.5"))
    backend = _GuardedAsyncBackend(proxy_endpoint=("127.0.0.1", 8888))

    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        await backend.connect_tcp("10.0.0.5", 443)


# --------------------------------------------------------------------------
# end to end through a real in-process proxy
# --------------------------------------------------------------------------


class _ProxyStub:
    """Minimal forward proxy that records what it was asked to do."""

    def __init__(self, *, status_line: bytes = b"HTTP/1.1 200 OK"):
        self.status_line = status_line
        self.requests: list[str] = []
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(8)
        self.port = self._server.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._stopping = False

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> "_ProxyStub":
        self._thread.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self._stopping = True
        try:
            # On Linux, closing a listening socket does not unblock a thread
            # already parked in accept(); nudge it with a throwaway connection
            # so the serving loop wakes up, rechecks _stopping, and returns.
            socket.create_connection(("127.0.0.1", self.port), timeout=1.0).close()
        except OSError:
            pass
        self._server.close()
        self._thread.join(timeout=2.0)

    def _serve(self) -> None:
        while not self._stopping:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            self.requests.append(data.split(b"\r\n", 1)[0].decode("latin-1"))
            body = b"proxied"
            conn.sendall(
                self.status_line
                + b"\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + body
            )


_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture
def no_target_dns(monkeypatch):
    """Fail DNS for anything but the loopback proxy.

    ``socket.create_connection`` resolves even a literal IP, so the loopback
    hop has to stay allowed. Any lookup of the *target* host means the guard
    tried to reach it directly, which is the regression this guards against.
    """
    real = socket.getaddrinfo

    def guarded(host, *args, **kwargs):
        if host not in _LOOPBACK:
            raise AssertionError(f"target host was resolved locally: {host!r}")
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


@pytest.fixture
def proxy_config(monkeypatch):
    def apply(url: str | None, *, required: bool = False):
        monkeypatch.setitem(
            fast_domain_config.egress.profiles,
            EGRESS_PROFILE_ASSETS,
            EgressProfile(proxy_url=url, proxy_required=required),
        )

    return apply


def test_guarded_client_routes_through_the_proxy(proxy_config, no_target_dns):
    with _ProxyStub() as proxy:
        proxy_config(proxy.url)
        with build_guarded_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0) as client:
            response = client.get("http://example.com/pic.png")

    assert response.status_code == 200
    assert response.content == b"proxied"
    # Absolute-form request line proves this went through a forward proxy.
    assert proxy.requests == ["GET http://example.com/pic.png HTTP/1.1"]


@pytest.mark.asyncio
async def test_guarded_async_client_routes_through_the_proxy(proxy_config, no_target_dns):
    with _ProxyStub() as proxy:
        proxy_config(proxy.url)
        async with build_guarded_async_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0) as client:
            response = await client.get("http://example.com/pic.png")

    assert response.status_code == 200
    assert proxy.requests == ["GET http://example.com/pic.png HTTP/1.1"]


def test_proxy_credentials_reach_the_proxy(proxy_config, no_target_dns):
    with _ProxyStub() as proxy:
        proxy_config(f"http://user:p%40ss@127.0.0.1:{proxy.port}")
        with build_guarded_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0) as client:
            client.get("http://example.com/pic.png")

    assert proxy.requests  # reached the proxy, not the target


def test_proxy_407_does_not_fall_back_to_a_direct_connection(proxy_config, no_target_dns):
    with _ProxyStub(status_line=b"HTTP/1.1 407 Proxy Authentication Required") as proxy:
        proxy_config(proxy.url)
        with build_guarded_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0) as client:
            response = client.get("http://example.com/pic.png")

    # The 407 surfaces to the caller; crucially the no_target_dns fixture proves
    # no direct connection to example.com was attempted as a fallback.
    assert response.status_code == 407


def test_dead_proxy_fails_instead_of_egressing_directly(proxy_config, no_target_dns):
    import httpx

    with _ProxyStub() as proxy:
        dead_url = proxy.url
    # The stub is now closed, so the proxy endpoint refuses connections. Prove
    # that here so a future regression in _ProxyStub teardown fails with a
    # clear message instead of a silent 200 further down.
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", proxy.port), timeout=1.0)
    proxy_config(dead_url)

    with build_guarded_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0) as client:
        with pytest.raises(httpx.ConnectError):
            client.get("http://example.com/pic.png")


def test_required_proxy_raises_before_any_socket(proxy_config):
    proxy_config(None, required=True)
    with pytest.raises(ProxyRequiredError):
        build_guarded_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0)


@pytest.mark.asyncio
async def test_required_proxy_raises_for_async_builder(proxy_config):
    proxy_config(None, required=True)
    with pytest.raises(ProxyRequiredError):
        build_guarded_async_httpx_client(profile=EGRESS_PROFILE_ASSETS, timeout=5.0)
