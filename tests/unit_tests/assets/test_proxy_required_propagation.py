"""ProxyRequiredError must reach the caller, not become a per-item failure.

Every asset egress path wraps its work in a broad ``except Exception`` that
records a per-item failure and bumps a retry counter. An operator
misconfiguration routed through those handlers would silently drain every
asset's retry budget and eventually disable it, so each path has to let
ProxyRequiredError through.
"""

from __future__ import annotations

import pytest

from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS, EgressProfile
from fast_domain.egress.proxy import ProxyRequiredError


@pytest.fixture
def proxy_required_but_missing(monkeypatch):
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_ASSETS,
        EgressProfile(proxy_required=True),
    )


@pytest.mark.asyncio
async def test_link_strategy_does_not_return_fallback_metadata(
    proxy_required_but_missing, fake_public_dns
):
    from fast_domain.assets.strategies.link_strategy import LinkStrategy

    with pytest.raises(ProxyRequiredError):
        await LinkStrategy().fetch_metadata_async(url="https://example.com/")


@pytest.mark.asyncio
async def test_youtube_strategy_does_not_return_fallback_metadata(
    proxy_required_but_missing, fake_public_dns
):
    from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy

    # Without an api_key the strategy returns fallback metadata before any
    # egress, so the proxy is genuinely not needed on that branch.
    strategy = YoutubeStrategy()
    strategy.api_key = "test-key"
    with pytest.raises(ProxyRequiredError):
        await strategy.fetch_metadata_async(video_id="dQw4w9WgXcQ")


def test_thumbnail_download_does_not_report_a_normal_failure(
    proxy_required_but_missing, fake_public_dns
):
    from fast_domain.assets.services.thumbnail_fetch_client import (
        YoutubeThumbnailFetchClient,
    )

    client = YoutubeThumbnailFetchClient()
    with pytest.raises(ProxyRequiredError):
        client.fetch_one(
            "https://i.ytimg.com/vi/abc/hqdefault.jpg",
            allowed_hosts=["i.ytimg.com"],
            max_size=1024,
        )


def test_site_check_does_not_become_a_per_link_error(
    proxy_required_but_missing, fake_public_dns
):
    from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService

    service = LinkSiteCheckService.__new__(LinkSiteCheckService)
    with pytest.raises(ProxyRequiredError):
        service._fetch_status("https://example.com/")


def test_screenshot_capture_does_not_swallow_it(
    proxy_required_but_missing, fake_public_dns
):
    from fast_domain.assets.services.screenshot_capture_client import (
        PlaywrightScreenshotCaptureClient,
        _chromium_launch_kwargs,
    )

    with pytest.raises(ProxyRequiredError):
        _chromium_launch_kwargs()

    client = PlaywrightScreenshotCaptureClient()
    with pytest.raises(ProxyRequiredError):
        client.capture("https://example.com/")


def test_ytdlp_download_service_does_not_mark_a_proxy_failure(monkeypatch, tmp_path):
    from unittest.mock import Mock

    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadMode
    from fast_domain.assets.services.youtube_download_service import (
        YoutubeDownloadService,
    )

    youtube = Mock(
        asset_item_id=1,
        download_requested=True,
        download_mode=YoutubeDownloadMode.NORMAL,
    )
    service = YoutubeDownloadService.__new__(YoutubeDownloadService)
    service.session = Mock()
    service.download_client = Mock()
    service.upload_root = tmp_path
    service._progress_clock = lambda: 0.0
    service.download_client.download.side_effect = ProxyRequiredError("proxy required")
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(service, "_load_download_candidate", lambda asset_id: youtube)
    monkeypatch.setattr(service, "_claim_for_processing", lambda model, *, force=False: True)

    with pytest.raises(ProxyRequiredError):
        service._download_model(youtube.asset_item_id)
