"""Explicitly routed and guarded httpx client builders."""

from __future__ import annotations

import typing
from collections.abc import MutableMapping

import httpcore
import httpx
from httpx._config import DEFAULT_LIMITS, Limits, create_ssl_context

from fast_domain.egress.policy import resolve_profile
from fast_domain.egress.proxy import ResolvedEgressProxy, resolve_egress_proxy
from fast_domain.egress.url_guard import resolve_external_fetch_ip

SOCKET_OPTION = tuple[int, int, int | bytes]


def _routed_proxy(resolved: ResolvedEgressProxy | None) -> str | httpx.Proxy | None:
    if resolved is None:
        return None
    if resolved.username is None:
        return resolved.server
    return httpx.Proxy(
        url=resolved.server,
        auth=(resolved.username, resolved.password or ""),
    )


def build_guarded_httpx_client(
    *,
    profile: str,
    timeout: float | httpx.Timeout | None,
    follow_redirects: bool = False,
    allow_private_networks: bool = False,
) -> httpx.Client:
    """Build a URL-admission and connect-time-pinned HTTP client."""
    resolved = resolve_egress_proxy(resolve_profile(profile))
    return httpx.Client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        transport=GuardedHTTPTransport(
            allow_private_networks=allow_private_networks,
            proxy=resolved.proxy if resolved else None,
            proxy_endpoint=resolved.endpoint if resolved else None,
        ),
    )


def build_guarded_async_httpx_client(
    *,
    profile: str,
    timeout: float | httpx.Timeout | None,
    follow_redirects: bool = False,
    allow_private_networks: bool = False,
    resolved_addresses: MutableMapping[tuple[str, int], str] | None = None,
) -> httpx.AsyncClient:
    """Build an async URL-admission and connect-time-pinned HTTP client."""
    resolved = resolve_egress_proxy(resolve_profile(profile))
    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=follow_redirects,
        transport=GuardedAsyncHTTPTransport(
            allow_private_networks=allow_private_networks,
            resolved_addresses=resolved_addresses,
            proxy=resolved.proxy if resolved else None,
            proxy_endpoint=resolved.endpoint if resolved else None,
        ),
    )


def build_routed_httpx_client(
    *,
    profile: str,
    timeout: float | httpx.Timeout | None,
    follow_redirects: bool = False,
) -> httpx.Client:
    """Build an explicit route-only client that ignores proxy environment variables."""
    resolved = resolve_egress_proxy(resolve_profile(profile))
    return httpx.Client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        transport=httpx.HTTPTransport(proxy=_routed_proxy(resolved), trust_env=True),
    )


def build_routed_async_httpx_client(
    *,
    profile: str,
    timeout: float | httpx.Timeout | None,
    follow_redirects: bool = False,
) -> httpx.AsyncClient:
    """Build an async explicit route-only client that ignores proxy environment variables."""
    resolved = resolve_egress_proxy(resolve_profile(profile))
    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=follow_redirects,
        transport=httpx.AsyncHTTPTransport(
            proxy=_routed_proxy(resolved), trust_env=True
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
