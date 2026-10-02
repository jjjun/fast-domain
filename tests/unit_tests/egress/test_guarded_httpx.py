import socket
from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.egress.httpx_client import _GuardedAsyncBackend, _GuardedSyncBackend
from fast_domain.egress.url_guard import UnsafeExternalUrlError
from tests.fixtures.egress import fake_addrinfo


def test_guarded_sync_backend_connects_to_validated_ip(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: fake_addrinfo("93.184.216.34"),
    )
    backend = _GuardedSyncBackend()
    backend.backend = Mock()
    backend.backend.connect_tcp.return_value = object()

    backend.connect_tcp("example.com", 443, timeout=1.0)

    backend.backend.connect_tcp.assert_called_once()
    args, kwargs = backend.backend.connect_tcp.call_args
    assert args[:2] == ("93.184.216.34", 443)
    assert kwargs["timeout"] == 1.0


def test_guarded_sync_backend_rejects_rebound_private_ip(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: fake_addrinfo("10.0.0.5"),
    )
    backend = _GuardedSyncBackend()

    with pytest.raises(UnsafeExternalUrlError, match="non-public"):
        backend.connect_tcp("example.com", 443)


async def test_guarded_async_backend_connects_to_validated_ip(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: fake_addrinfo("93.184.216.34"),
    )
    backend = _GuardedAsyncBackend()
    backend.backend = Mock()
    backend.backend.connect_tcp = AsyncMock(return_value=object())

    await backend.connect_tcp("example.com", 443, timeout=1.0)

    backend.backend.connect_tcp.assert_called_once()
    args, kwargs = backend.backend.connect_tcp.call_args
    assert args[:2] == ("93.184.216.34", 443)
    assert kwargs["timeout"] == 1.0
