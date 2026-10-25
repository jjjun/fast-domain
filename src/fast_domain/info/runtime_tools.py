"""Cached runtime-tool reports for `/info`, adapting `fast_domain.ytdlp.probe`.

The probes themselves live in `fast_domain.ytdlp.probe`; this module supplies
their settings and child environment from `config.assets`, converts the
results to the report dataclasses and owns the caching.
"""

from __future__ import annotations

import asyncio

from fast_domain.assets.config import build_ytdlp_settings
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.subprocess_env import build_subprocess_env
from fast_domain.info import cache
from fast_domain.info.models import RuntimeToolInfo, YoutubeDownloadInfo
from fast_domain.ytdlp.probe import (
    YT_DLP_STALE_VERSION_DAYS,
    ToolStatus,
    probe_ffprobe,
    probe_po_token_provider,
    youtube_probes,
    yt_dlp_version_age_days,
)

__all__ = [
    "YT_DLP_STALE_VERSION_DAYS",
    "collect_po_token_provider_info",
    "collect_verification_ffprobe_info",
    "collect_youtube_download_info",
    "collect_youtube_download_info_async",
    "yt_dlp_version_age_days",
]


def _to_runtime_tool_info(status: ToolStatus) -> RuntimeToolInfo:
    return RuntimeToolInfo(
        name=status.name,
        configured_binary=status.configured_binary,
        resolved_path=status.resolved_path,
        available=status.available,
        status=status.status,
        in_project_env=status.in_project_env,
        version=status.version,
        normalized_version=status.normalized_version,
        version_age_days=status.version_age_days,
        minimum_version=status.minimum_version,
        error=status.error,
    )


def collect_verification_ffprobe_info() -> RuntimeToolInfo:
    return _to_runtime_tool_info(
        probe_ffprobe(
            fast_domain_config.assets.verification_ffprobe_binary,
            build_subprocess_env(),
        )
    )


def collect_po_token_provider_info(*, bypass_cache: bool = False) -> list[RuntimeToolInfo]:
    """Probe PO Token provider readiness only (plugin discovery + `/ping`).

    Cached separately from `collect_youtube_download_info`, which also probes
    yt-dlp/node/ffmpeg/ffprobe versions the download client's per-download
    readiness gate does not need (fast-domain#356).
    """
    if not bypass_cache:
        cached = cache.get_cached_po_token_provider_info()
        if cached is not None:
            return cached
    tools = [
        _to_runtime_tool_info(status)
        for status in probe_po_token_provider(
            build_ytdlp_settings(fast_domain_config.assets)
        )
    ]
    if not bypass_cache:
        cache.set_cached_po_token_provider_info(tools)
    return tools


def _build_youtube_download_info(tools: list[RuntimeToolInfo]) -> YoutubeDownloadInfo:
    enabled = bool(getattr(fast_domain_config.assets, "youtube_download_enabled", False))
    return YoutubeDownloadInfo(
        enabled,
        "disabled"
        if not enabled
        else "ok"
        if all(tool.status == "ok" for tool in tools)
        else "unavailable",
        tools,
    )


def _cached_youtube_download_info(*, bypass_cache: bool) -> YoutubeDownloadInfo | None:
    return None if bypass_cache else cache.get_cached_youtube_download_info()


def _finalize_youtube_download_info(
    tools: list[RuntimeToolInfo], *, bypass_cache: bool
) -> YoutubeDownloadInfo:
    info = _build_youtube_download_info(tools)
    if not bypass_cache:
        cache.set_cached_youtube_download_info(info)
    return info


def _youtube_probes():
    return youtube_probes(
        build_ytdlp_settings(fast_domain_config.assets), build_subprocess_env()
    )


def collect_youtube_download_info(*, bypass_cache: bool = False) -> YoutubeDownloadInfo:
    cached = _cached_youtube_download_info(bypass_cache=bypass_cache)
    if cached is not None:
        return cached
    tools = [_to_runtime_tool_info(probe()) for probe in _youtube_probes()]
    return _finalize_youtube_download_info(tools, bypass_cache=bypass_cache)


async def collect_youtube_download_info_async(
    *, bypass_cache: bool = False
) -> YoutubeDownloadInfo:
    cached = _cached_youtube_download_info(bypass_cache=bypass_cache)
    if cached is not None:
        return cached
    statuses = await asyncio.gather(
        *(asyncio.to_thread(probe) for probe in _youtube_probes())
    )
    tools = [_to_runtime_tool_info(status) for status in statuses]
    return _finalize_youtube_download_info(tools, bypass_cache=bypass_cache)
