"""httpx transports that pin guarded external fetches to validated IPs."""

from __future__ import annotations

import typing
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from urllib.parse import unquote, urlparse

import httpcore
import httpx
from httpx._config import DEFAULT_LIMITS, Limits, create_ssl_context

from fast_domain.assets.services.url_fetch_guard import resolve_external_fetch_ip
from fast_domain.config import config as fast_domain_config

SOCKET_OPTION = tuple[int, int, int | bytes]

class ProxyRequiredError(RuntimeError):
    """Raised when guarded asset egress requires a proxy that is not usable.

    Deliberately a RuntimeError and not a ValueError: ``UnsafeExternalUrlError``
    is a ValueError and call sites convert those into per-URL ValidationError.
    A misconfigured proxy is an operator fault and must not be laundered into a
    per-URL rejection or absorbed by a download retry loop.
    """


@dataclass(frozen=True)
class ResolvedExternalFetchProxy:
    """A validated egress proxy for guarded asset fetches."""

    proxy: httpcore.Proxy
    endpoint: tuple[str, int]
    server: str
    # repr=False: these carry proxy credentials, and this object is a live local
    # in every guarded client build, so it appears in any traceback rendered
    # with frame locals.
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)


def redact_proxy_url(url: str) -> str:
    """Strip any userinfo from a proxy URL so it is safe to log.

    Deliberately does not assume the value parses as a URL: the values that
    reach it are the malformed ones. Everything up to the last "@" is dropped,
    which over-redacts a proxy URL that has an "@" in its path and under-redacts
    nothing.
    """
    _, separator, after_last_at = url.rpartition("@")
    if not separator:
        return url
    scheme, scheme_separator, _ = url.partition("://")
    prefix = f"{scheme}{scheme_separator}" if scheme_separator else ""
    return f"{prefix}***@{after_last_at}"


def resolve_external_fetch_proxy(cfg: typing.Any = None) -> ResolvedExternalFetchProxy | None:
    """Resolve the configured assets egress proxy, or None when unset.

    Raises ProxyRequiredError when the proxy is required but unset, or when a
    proxy URL is configured but unusable. Called from the guarded client
    builders, so every guarded egress path fails closed before a socket exists.
    """
    cfg = fast_domain_config.assets if cfg is None else cfg
    raw = (getattr(cfg, "external_fetch_proxy_url", None) or "").strip()
    if not raw:
        if getattr(cfg, "external_fetch_proxy_required", False):
            raise ProxyRequiredError(
                "assets.external_fetch_proxy_required is set but "
                "assets.external_fetch_proxy_url is empty"
            )
        return None

    def _reject(detail: str) -> ProxyRequiredError:
        return ProxyRequiredError(
            f"assets.external_fetch_proxy_url {detail}: {redact_proxy_url(raw)}"
        )

    try:
        parsed = urlparse(raw)
        hostname = parsed.hostname
        port = parsed.port
    except (ValueError, TypeError) as exc:
        raise _reject("is not a valid URL") from exc

    # socks5:// lands here too: httpcore would import socksio lazily on first
    # connect, which is not a declared dependency. A config error beats an
    # ImportError from inside the connection pool.
    if parsed.scheme not in {"http", "https"} or not hostname:
        raise _reject("must be an http or https URL")

    port = port or (443 if parsed.scheme == "https" else 80)
    # urlparse strips the brackets from an IPv6 literal; httpcore needs them
    # back in the URL, but reports the bare form as the connection origin host.
    literal = f"[{hostname}]" if ":" in hostname else hostname
    server = f"{parsed.scheme}://{literal}:{port}"
    # httpcore.Proxy silently DROPS userinfo embedded in the URL, so the
    # credentials have to be parsed here and passed as auth. An empty username
    # with a password is still userinfo, and dropping it would send an
    # unauthenticated request that fails with an opaque 407.
    has_userinfo = parsed.username is not None or parsed.password is not None
    username = unquote(parsed.username or "") if has_userinfo else None
    password = unquote(parsed.password or "") if has_userinfo else None
    # Encode here rather than letting httpcore do it: it rejects non-ASCII str
    # credentials with a TypeError, while RFC 7617 allows UTF-8.
    auth = (
        (username.encode("utf-8"), (password or "").encode("utf-8"))
        if username is not None
        else None
    )

    try:
        proxy = httpcore.Proxy(url=server, auth=auth)
    except (ValueError, TypeError) as exc:
        raise _reject("is not usable") from exc

    return ResolvedExternalFetchProxy(
        proxy=proxy,
        endpoint=(hostname, port),
        server=server,
        username=username,
        password=password,
    )


def build_guarded_httpx_client(
    *,
    timeout: float | httpx.Timeout | None,
    follow_redirects: bool = False,
    allow_private_networks: bool = False,
) -> httpx.Client:
    resolved = resolve_external_fetch_proxy()
    return httpx.Client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        transport=GuardedHTTPTransport(
            allow_private_networks=allow_private_networks,
            proxy=resolved.proxy if resolved is not None else None,
            proxy_endpoint=resolved.endpoint if resolved is not None else None,
        ),
    )


def build_guarded_async_httpx_client(
    *,
    timeout: float | httpx.Timeout | None,
    follow_redirects: bool = False,
    allow_private_networks: bool = False,
    resolved_addresses: MutableMapping[tuple[str, int], str] | None = None,
) -> httpx.AsyncClient:
    resolved = resolve_external_fetch_proxy()
    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=follow_redirects,
        transport=GuardedAsyncHTTPTransport(
            allow_private_networks=allow_private_networks,
            resolved_addresses=resolved_addresses,
            proxy=resolved.proxy if resolved is not None else None,
            proxy_endpoint=resolved.endpoint if resolved is not None else None,
        ),
    )


class GuardedHTTPTransport(httpx.HTTPTransport):
    """HTTP transport that connects to the IP resolved by the URL guard."""

    def __init__(
        self,
        *,
        allow_private_networks: bool = False,
        verify: httpx._types.VerifyTypes = True,
        cert: httpx._types.CertTypes | None = None,
        http1: bool = True,
        http2: bool = False,
        limits: Limits = DEFAULT_LIMITS,
        trust_env: bool = True,
        local_address: str | None = None,
        retries: int = 0,
        socket_options: typing.Iterable[SOCKET_OPTION] | None = None,
        proxy: httpcore.Proxy | None = None,
        proxy_endpoint: tuple[str, int] | None = None,
    ) -> None:
        ssl_context = create_ssl_context(verify=verify, cert=cert, trust_env=trust_env)
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl_context,
            proxy=proxy,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            http1=http1,
            http2=http2,
            local_address=local_address,
            retries=retries,
            network_backend=_GuardedSyncBackend(
                allow_private_networks=allow_private_networks,
                proxy_endpoint=proxy_endpoint,
            ),
            socket_options=socket_options,
        )


class GuardedAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """Async HTTP transport that connects to the IP resolved by the URL guard."""

    def __init__(
        self,
        *,
        allow_private_networks: bool = False,
        verify: httpx._types.VerifyTypes = True,
        cert: httpx._types.CertTypes | None = None,
        http1: bool = True,
        http2: bool = False,
        limits: Limits = DEFAULT_LIMITS,
        trust_env: bool = True,
        local_address: str | None = None,
        retries: int = 0,
        socket_options: typing.Iterable[SOCKET_OPTION] | None = None,
        resolved_addresses: MutableMapping[tuple[str, int], str] | None = None,
        proxy: httpcore.Proxy | None = None,
        proxy_endpoint: tuple[str, int] | None = None,
    ) -> None:
        ssl_context = create_ssl_context(verify=verify, cert=cert, trust_env=trust_env)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context,
            proxy=proxy,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            http1=http1,
            http2=http2,
            local_address=local_address,
            retries=retries,
            network_backend=_GuardedAsyncBackend(
                allow_private_networks=allow_private_networks,
                resolved_addresses=resolved_addresses,
                proxy_endpoint=proxy_endpoint,
            ),
            socket_options=socket_options,
        )


def _is_proxy_endpoint(
    proxy_endpoint: tuple[str, int] | None, hostname: str, port: int
) -> bool:
    """Whether this connection is the hop to the configured proxy itself.

    An exact (host, port) match against operator configuration only. The proxy
    endpoint is typically private (127.0.0.1:8888), so it has to skip the
    public-address check that applies to fetch targets. In proxy mode httpcore
    only ever asks the backend to connect to the proxy origin, so no
    externally supplied target host can reach this branch.
    """
    if proxy_endpoint is None:
        return False
    return (hostname.lower(), port) == proxy_endpoint


class _GuardedSyncBackend:
    def __init__(
        self,
        *,
        allow_private_networks: bool = False,
        proxy_endpoint: tuple[str, int] | None = None,
    ) -> None:
        self.allow_private_networks = allow_private_networks
        self.proxy_endpoint = proxy_endpoint
        self.backend = httpcore.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: typing.Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        hostname = _decode_host(host)
        if _is_proxy_endpoint(self.proxy_endpoint, hostname, port):
            connect_host = hostname
        else:
            connect_host = resolve_external_fetch_ip(
                hostname,
                port=port,
                scheme=_scheme_for_port(port),
                allow_private_networks=self.allow_private_networks,
            )
        return self.backend.connect_tcp(
            connect_host,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: typing.Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        return self.backend.connect_unix_socket(
            path,
            timeout=timeout,
            socket_options=socket_options,
        )

    def sleep(self, seconds: float) -> None:
        self.backend.sleep(seconds)


class _GuardedAsyncBackend:
    def __init__(
        self,
        *,
        allow_private_networks: bool = False,
        resolved_addresses: MutableMapping[tuple[str, int], str] | None = None,
        proxy_endpoint: tuple[str, int] | None = None,
    ) -> None:
        self.allow_private_networks = allow_private_networks
        self.resolved_addresses = resolved_addresses
        self.proxy_endpoint = proxy_endpoint
        self.backend = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: typing.Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        hostname = _decode_host(host)
        if _is_proxy_endpoint(self.proxy_endpoint, hostname, port):
            return await self.backend.connect_tcp(
                hostname,
                port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )
        connect_host = (
            self.resolved_addresses.get((hostname, port))
            if self.resolved_addresses is not None
            else None
        )
        if connect_host is None:
            connect_host = resolve_external_fetch_ip(
                hostname,
                port=port,
                scheme=_scheme_for_port(port),
                allow_private_networks=self.allow_private_networks,
            )
        return await self.backend.connect_tcp(
            connect_host,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: typing.Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        return await self.backend.connect_unix_socket(
            path,
            timeout=timeout,
            socket_options=socket_options,
        )

    async def sleep(self, seconds: float) -> None:
        await self.backend.sleep(seconds)


def _decode_host(host: str | bytes) -> str:
    return host.decode("ascii") if isinstance(host, bytes) else host


def _scheme_for_port(port: int) -> str:
    return "https" if port == 443 else "http"
