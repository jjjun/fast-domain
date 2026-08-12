"""Compatibility re-export for the shared egress URL guard."""

from fast_domain.egress.url_guard import (
    UnsafeExternalUrlError,
    ValidatedExternalFetchUrl,
    resolve_external_fetch_ip,
    validate_external_fetch_url,
    validate_external_fetch_url_async,
    validate_external_redirect_url,
)

__all__ = [
    "UnsafeExternalUrlError",
    "ValidatedExternalFetchUrl",
    "resolve_external_fetch_ip",
    "validate_external_fetch_url",
    "validate_external_fetch_url_async",
    "validate_external_redirect_url",
]
