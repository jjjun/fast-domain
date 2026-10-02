"""Unit tests for external URL fetch guards."""

import asyncio
import socket
import threading

import pytest

from fast_domain.egress.url_guard import (
    UnsafeExternalUrlError,
    resolve_external_fetch_ip,
    validate_external_fetch_url,
    validate_external_fetch_url_async,
    validate_external_redirect_url,
)


def _fake_addrinfo(ip: str):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]


def test_validate_external_fetch_url_allows_public_host(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _fake_addrinfo("93.184.216.34"))

    result = validate_external_fetch_url("https://example.com/path")

    assert result == "https://example.com/path"


def test_validate_external_fetch_url_rejects_loopback_ip():
    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        validate_external_fetch_url("http://127.0.0.1/admin")


def test_validate_external_fetch_url_rejects_private_dns_result(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _fake_addrinfo("10.0.0.5"))

    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        validate_external_fetch_url("https://internal.example.test")


def test_resolve_external_fetch_ip_returns_public_ip(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _fake_addrinfo("93.184.216.34"))

    assert (
        resolve_external_fetch_ip(
            "example.com",
            port=443,
            scheme="https",
        )
        == "93.184.216.34"
    )


def test_validate_external_fetch_url_rejects_unlisted_host(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _fake_addrinfo("93.184.216.34"))

    with pytest.raises(UnsafeExternalUrlError, match="not allowed"):
        validate_external_fetch_url(
            "https://example.com",
            allowed_hosts=["img.youtube.com"],
        )


def test_validate_external_redirect_url_rejects_private_target():
    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        validate_external_redirect_url(
            base_url="https://example.com",
            location="http://169.254.169.254/latest/meta-data",
        )


def test_validate_external_redirect_url_rejects_unlisted_public_host(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _fake_addrinfo("93.184.216.34"))

    with pytest.raises(UnsafeExternalUrlError, match="not allowed"):
        validate_external_redirect_url(
            base_url="https://img.youtube.com",
            location="https://example.com/image.jpg",
            allowed_hosts=["img.youtube.com"],
        )


@pytest.mark.anyio
async def test_async_validation_resolves_once_without_stalling_event_loop(monkeypatch):
    calls = 0
    resolver_entered = threading.Event()
    release_resolver = threading.Event()

    def delayed_getaddrinfo(*args, **kwargs):
        nonlocal calls
        calls += 1
        resolver_entered.set()
        release_resolver.wait(timeout=5)
        return _fake_addrinfo("93.184.216.34")

    monkeypatch.setattr(socket, "getaddrinfo", delayed_getaddrinfo)

    validation = asyncio.create_task(
        validate_external_fetch_url_async("https://example.com/path")
    )

    assert await asyncio.to_thread(resolver_entered.wait, 5)
    assert not validation.done()
    assert calls == 1
    release_resolver.set()
    validated_url = await validation
    assert validated_url.ip == "93.184.216.34"
    redirected_url = await validate_external_fetch_url_async(
        "https://example.com/redirected",
        validated_addresses={(validated_url.hostname, validated_url.port): validated_url.ip},
    )
    assert redirected_url.ip == "93.184.216.34"
    assert calls == 1
