"""Compatibility re-exports for guarded egress HTTP clients."""

from fast_domain.egress.httpx_client import (
    GuardedAsyncHTTPTransport,
    GuardedHTTPTransport,
    _GuardedAsyncBackend,
    _GuardedSyncBackend,
    build_guarded_async_httpx_client,
    build_guarded_httpx_client,
)
from fast_domain.egress.proxy import ProxyRequiredError

__all__ = [
    "GuardedAsyncHTTPTransport",
    "GuardedHTTPTransport",
    "ProxyRequiredError",
    "_GuardedAsyncBackend",
    "_GuardedSyncBackend",
    "build_guarded_async_httpx_client",
    "build_guarded_httpx_client",
]
