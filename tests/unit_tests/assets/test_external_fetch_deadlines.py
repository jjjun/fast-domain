from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager, contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService
from fast_domain.assets.services.screenshot_capture_client import (
    PlaywrightScreenshotCaptureClient,
)
from fast_domain.assets.services.sync_asset_ingestion_service import (
    SyncAssetIngestionService,
)
from fast_domain.assets.services.thumbnail_fetch_client import (
    YoutubeThumbnailFetchClient,
)
from fast_domain.assets.strategies.link_strategy import LinkStrategy
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
from fast_domain.config import config
from fast_domain.egress import deadline as deadline_module
from fast_domain.egress.deadline import ExternalFetchDeadline


class _SlowByteStream(httpx.SyncByteStream):
    def __iter__(self):
        for _ in range(20):
            time.sleep(0.01)
            yield b"x"

    def close(self):
        pass


class _SlowAsyncByteStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        for _ in range(20):
            await asyncio.sleep(0.01)
            yield b"x"

    async def aclose(self):
        pass


def _slow_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "image/jpeg"},
        stream=_SlowByteStream(),
    )


def _slow_async_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "image/jpeg"},
        stream=_SlowAsyncByteStream(),
    )


@pytest.fixture
def short_deadline(monkeypatch):
    monkeypatch.setattr(config.assets, "external_fetch_deadline_seconds", 0.025)
    monkeypatch.setattr(config.assets, "external_fetch_allow_private_networks", False)
    monkeypatch.setattr(config.assets, "external_fetch_allowed_hosts", None)


def test_external_fetch_deadline_builds_operation_timeouts():
    deadline = ExternalFetchDeadline(1.0)

    timeout = deadline.httpx_timeout(5.0)

    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect <= 1.0
    assert timeout.read <= 1.0
    assert timeout.write <= 1.0
    assert timeout.pool <= 1.0


def test_external_fetch_deadline_remaining_is_capped_at_configured_timeout(monkeypatch):
    monotonic = Mock(side_effect=[1_000_000.0, 1_000_000.0])
    monkeypatch.setattr(
        deadline_module,
        "time",
        SimpleNamespace(monotonic=monotonic),
    )
    deadline = ExternalFetchDeadline(0.025)

    assert deadline.remaining_seconds == 0.025
    assert monotonic.call_count == 2


def test_external_fetch_deadline_remaining_shrinks_after_time_passes(monkeypatch):
    monotonic = Mock(side_effect=[1_000_000.0, 1_000_000.01])
    monkeypatch.setattr(
        deadline_module,
        "time",
        SimpleNamespace(monotonic=monotonic),
    )
    deadline = ExternalFetchDeadline(1.0)

    assert 0 < deadline.remaining_seconds < deadline.timeout_seconds
    assert monotonic.call_count == 2


def test_thumbnail_fetch_stops_a_slow_drip_response(monkeypatch, short_deadline):
    from fast_domain.assets.services import thumbnail_fetch_client as module

    @contextmanager
    def build_client(**kwargs):
        assert isinstance(kwargs["timeout"], httpx.Timeout)
        with httpx.Client(transport=httpx.MockTransport(_slow_response)) as client:
            yield client

    monkeypatch.setattr(module, "validate_external_fetch_url", lambda url, **kwargs: url)
    monkeypatch.setattr(module, "build_guarded_httpx_client", build_client)
    started = time.monotonic()

    result = YoutubeThumbnailFetchClient().fetch_one(
        "https://img.youtube.com/thumb.jpg",
        allowed_hosts=["img.youtube.com"],
        max_size=1024,
    )

    assert result is None
    assert time.monotonic() - started < 0.25


def test_site_check_uses_deadline_bounded_timeout(monkeypatch, short_deadline):
    from fast_domain.assets.models.asset_item_link import SiteCheckStatus
    from fast_domain.assets.services import link_site_check_service as module

    class _Client:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def head(self, url):
            raise httpx.TimeoutException("read timed out")

    @contextmanager
    def build_client(**kwargs):
        timeout = kwargs["timeout"]
        assert isinstance(timeout, httpx.Timeout)
        assert timeout.read <= config.assets.external_fetch_deadline_seconds
        yield _Client()

    monkeypatch.setattr(module, "validate_external_fetch_url", lambda url, **kwargs: url)
    monkeypatch.setattr(module, "build_guarded_httpx_client", build_client)

    result = LinkSiteCheckService(session=Mock())._fetch_status("https://example.com")

    assert result == (None, SiteCheckStatus.TIMEOUT)


@pytest.mark.asyncio
async def test_link_metadata_fetch_stops_a_slow_drip_response(monkeypatch, short_deadline):
    from fast_domain.assets.strategies import link_strategy as module

    @asynccontextmanager
    async def build_client(**kwargs):
        assert isinstance(kwargs["timeout"], httpx.Timeout)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(_slow_async_response)
        ) as client:
            yield client

    validated_url = SimpleNamespace(
        url="https://example.com",
        hostname="example.com",
        port=443,
        ip="93.184.216.34",
    )

    async def validate_url(url, **kwargs):
        return validated_url

    monkeypatch.setattr(module, "validate_external_fetch_url_async", validate_url)
    monkeypatch.setattr(module, "build_guarded_async_httpx_client", build_client)
    started = time.monotonic()

    with pytest.raises(httpx.TimeoutException):
        await LinkStrategy()._fetch_from_url_async("https://example.com")

    assert time.monotonic() - started < 0.25


@pytest.mark.asyncio
async def test_youtube_metadata_fetch_stops_at_the_overall_deadline(
    monkeypatch,
    short_deadline,
):
    from fast_domain.assets.strategies import youtube_strategy as module

    class _SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(1)
            return httpx.Response(200, json={"items": []}, request=request)

        async def aclose(self):
            pass

    @asynccontextmanager
    async def build_client(**kwargs):
        assert isinstance(kwargs["timeout"], httpx.Timeout)
        async with httpx.AsyncClient(transport=_SlowTransport()) as client:
            yield client

    monkeypatch.setattr(module, "validate_external_fetch_url", lambda url, **kwargs: url)
    monkeypatch.setattr(module, "build_guarded_async_httpx_client", build_client)
    started = time.monotonic()

    with pytest.raises(httpx.TimeoutException):
        await YoutubeStrategy(api_key="test")._fetch_from_api_async("dQw4w9WgXcQ")

    assert time.monotonic() - started < 0.25


def test_image_ingestion_stops_a_slow_drip_response(monkeypatch, short_deadline):
    from fast_domain.assets.services import sync_asset_ingestion_service as module
    from fast_domain.exceptions import ServiceError

    @contextmanager
    def build_client(**kwargs):
        assert isinstance(kwargs["timeout"], httpx.Timeout)
        with httpx.Client(transport=httpx.MockTransport(_slow_response)) as client:
            yield client

    monkeypatch.setattr(module, "validate_external_fetch_url", lambda url, **kwargs: url)
    monkeypatch.setattr(module, "build_guarded_httpx_client", build_client)
    started = time.monotonic()

    with pytest.raises(ServiceError) as exc_info:
        SyncAssetIngestionService(session=Mock())._download_image_bytes(
            "https://example.com/image.jpg"
        )

    assert isinstance(exc_info.value.__cause__, httpx.TimeoutException)
    assert time.monotonic() - started < 0.25


def test_sync_screenshot_route_aborts_a_slow_drip_response(monkeypatch, short_deadline):
    from fast_domain.assets.services import screenshot_capture_client as module

    @contextmanager
    def build_client(**kwargs):
        assert isinstance(kwargs["timeout"], httpx.Timeout)
        with httpx.Client(transport=httpx.MockTransport(_slow_response)) as client:
            yield client

    monkeypatch.setattr(module, "build_guarded_httpx_client", build_client)
    client = PlaywrightScreenshotCaptureClient()
    monkeypatch.setattr(client, "_validate_url", lambda url: url)
    route = SimpleNamespace(abort=Mock(), fulfill=Mock())
    request = SimpleNamespace(
        url="https://example.com/page",
        method="GET",
        headers={},
        resource_type="document",
    )
    started = time.monotonic()

    client._handle_route(route, request)

    assert route.abort.call_count == 1
    route.fulfill.assert_not_called()
    assert time.monotonic() - started < 0.25


@pytest.mark.asyncio
async def test_async_screenshot_route_aborts_a_slow_drip_response(
    monkeypatch,
    short_deadline,
):
    from fast_domain.assets.services import screenshot_capture_client as module

    @asynccontextmanager
    async def build_client(**kwargs):
        assert isinstance(kwargs["timeout"], httpx.Timeout)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(_slow_async_response)
        ) as client:
            yield client

    monkeypatch.setattr(module, "build_guarded_async_httpx_client", build_client)
    client = PlaywrightScreenshotCaptureClient()
    monkeypatch.setattr(client, "_validate_url", lambda url: url)
    route = SimpleNamespace(abort=AsyncMock(), fulfill=AsyncMock())
    request = SimpleNamespace(
        url="https://example.com/page",
        method="GET",
        headers={},
        resource_type="document",
    )
    started = time.monotonic()

    await client._handle_route_async(route, request)

    route.abort.assert_awaited_once()
    route.fulfill.assert_not_awaited()
    assert time.monotonic() - started < 0.25


@pytest.mark.asyncio
async def test_html_metadata_parse_returns_when_deadline_expires(monkeypatch):
    monkeypatch.setattr(config.assets, "external_fetch_deadline_seconds", 0.025)
    strategy = LinkStrategy()

    def slow_parse(*, url, html):
        time.sleep(0.1)
        return {"title": "late"}

    monkeypatch.setattr(strategy, "_extract_metadata_from_html", slow_parse)
    started = time.monotonic()

    with pytest.raises(httpx.TimeoutException):
        await strategy._extract_metadata_with_deadline(
            url="https://example.com",
            html=b"<html></html>",
            deadline=ExternalFetchDeadline(0.025),
        )

    assert time.monotonic() - started < 0.25
