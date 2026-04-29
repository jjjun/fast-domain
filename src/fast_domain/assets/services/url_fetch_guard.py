"""Guards for server-side fetches of externally supplied URLs."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse


class UnsafeExternalUrlError(ValueError):
    """Raised when a URL is not safe for server-side fetching."""


def validate_external_fetch_url(
    url: str,
    *,
    allowed_hosts: list[str] | None = None,
    allow_private_networks: bool = False,
) -> str:
    """Validate a URL before server-side fetching and return the stripped URL."""
    normalized = (url or "").strip()
    parsed = urlparse(normalized)

    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise UnsafeExternalUrlError("url must be a valid http or https URL")

    hostname = parsed.hostname
    if not hostname:
        raise UnsafeExternalUrlError("url host is required")

    allowed = {host.lower() for host in (allowed_hosts or [])}
    if allowed and hostname.lower() not in allowed:
        raise UnsafeExternalUrlError(f"url host is not allowed: {hostname}")

    if not allow_private_networks:
        _ensure_public_host(hostname, parsed.port, parsed.scheme)

    return normalized


def resolve_external_fetch_ip(
    hostname: str,
    *,
    port: int | None,
    scheme: str,
    allow_private_networks: bool = False,
) -> str:
    """Resolve a hostname for a guarded outbound connection.

    When private networks are disallowed, every resolved address must be public.
    The returned IP can then be used as the TCP connect target while keeping the
    original hostname for HTTP Host and TLS SNI.
    """
    addresses = _resolve_host_ips(hostname, port, scheme)
    if not allow_private_networks:
        for ip in addresses:
            if not ip.is_global:
                raise UnsafeExternalUrlError(
                    f"url host resolves to a non-public network address: {hostname}"
                )
    return str(addresses[0])


def validate_external_redirect_url(
    *,
    base_url: str,
    location: str,
    allowed_hosts: list[str] | None = None,
    allow_private_networks: bool = False,
) -> str:
    """Resolve and validate a redirect target."""
    if not location:
        raise UnsafeExternalUrlError("redirect location is empty")
    return validate_external_fetch_url(
        urljoin(base_url, location),
        allowed_hosts=allowed_hosts,
        allow_private_networks=allow_private_networks,
    )


def _ensure_public_host(hostname: str, port: int | None, scheme: str) -> None:
    resolve_external_fetch_ip(
        hostname,
        port=port,
        scheme=scheme,
        allow_private_networks=False,
    )


def _resolve_host_ips(hostname: str, port: int | None, scheme: str) -> list[ipaddress._BaseAddress]:
    try:
        return [ipaddress.ip_address(hostname)]
    except ValueError:
        pass

    resolved_port = port or (443 if scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(
            hostname,
            resolved_port,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise UnsafeExternalUrlError(f"url host could not be resolved: {hostname}") from exc

    addresses: list[ipaddress._BaseAddress] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        addresses.append(ipaddress.ip_address(sockaddr[0]))

    if not addresses:
        raise UnsafeExternalUrlError(f"url host could not be resolved: {hostname}")
    return addresses
