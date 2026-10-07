"""Validation and resolution of configured forward proxies."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import unquote, urlparse

import httpcore

from fast_domain.egress.config import EgressProfile
from fast_domain.redaction import redact_url_userinfo


class ProxyRequiredError(RuntimeError):
    """Raised when an egress profile requires a proxy that is not usable."""


@dataclass(frozen=True)
class ResolvedEgressProxy:
    """A validated egress proxy."""

    proxy: httpcore.Proxy
    endpoint: tuple[str, int]
    server: str
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)


def redact_proxy_url(url: str) -> str:
    """Strip any userinfo from a proxy URL so it is safe to log."""
    redacted = redact_url_userinfo(url, replacement="***", preserve_username=False)
    if redacted != url:
        return redacted
    _, separator, after_last_at = url.rpartition("@")
    if not separator:
        return url
    scheme, scheme_separator, _ = url.partition("://")
    prefix = f"{scheme}{scheme_separator}" if scheme_separator else ""
    return f"{prefix}***@{after_last_at}"


def resolve_egress_proxy(profile: EgressProfile) -> ResolvedEgressProxy | None:
    """Resolve a profile proxy, failing closed when it is required."""
    raw = (profile.proxy_url or "").strip()
    if not raw:
        if profile.proxy_required:
            raise ProxyRequiredError("egress proxy is required but proxy_url is empty")
        return None

    def _reject(detail: str) -> ProxyRequiredError:
        return ProxyRequiredError(f"egress proxy {detail}: {redact_proxy_url(raw)}")

    try:
        parsed = urlparse(raw)
        hostname = parsed.hostname
        port = parsed.port
    except (ValueError, TypeError) as exc:
        raise _reject("is not a valid URL") from exc
    if parsed.scheme not in {"http", "https"} or not hostname:
        raise _reject("must be an http or https URL")
    port = port or (443 if parsed.scheme == "https" else 80)
    literal = f"[{hostname}]" if ":" in hostname else hostname
    server = f"{parsed.scheme}://{literal}:{port}"
    has_userinfo = parsed.username is not None or parsed.password is not None
    username = unquote(parsed.username or "") if has_userinfo else None
    password = unquote(parsed.password or "") if has_userinfo else None
    auth = (
        (username.encode("utf-8"), (password or "").encode("utf-8"))
        if username is not None
        else None
    )
    try:
        proxy = httpcore.Proxy(url=server, auth=auth)
    except (ValueError, TypeError) as exc:
        raise _reject("is not usable") from exc
    return ResolvedEgressProxy(proxy, (hostname, port), server, username, password)
