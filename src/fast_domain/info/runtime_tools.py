from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import sys
import threading
from datetime import date, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import httpx

from fast_domain.config import config as fast_domain_config
from fast_domain.egress.proxy import redact_proxy_url
from fast_domain.egress.subprocess_env import build_subprocess_env
from fast_domain.info import cache
from fast_domain.info.models import RuntimeToolInfo, YoutubeDownloadInfo
from fast_domain.redaction import redact_sensitive_text

YT_DLP_STALE_VERSION_DAYS = 90
FFMPEG_MINIMUM_VERSION: tuple[int, ...] | None = (6, 1, 1)
NODE_MINIMUM_VERSION: tuple[int, ...] = (22, 0, 0)
YT_DLP_PLUGIN_LOAD_LOCK = threading.Lock()
_ABSOLUTE_PATH_PATTERN = re.compile(r"(?<![\w:])(?:[A-Za-z]:[\\/]|\\\\|/)[^\r\n\t\"'<>|]+")


def _first_output_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _sanitize_tool_output(text: str) -> str:
    line = _first_output_line(text)
    line = redact_sensitive_text(line)
    return _ABSOLUTE_PATH_PATTERN.sub("[PATH]", line)[:256]


def _is_in_project_env(resolved_path: str) -> bool:
    if sys.prefix == sys.base_prefix:
        return False
    try:
        Path(resolved_path).resolve().relative_to(Path(sys.prefix).resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def yt_dlp_version_age_days(version: str, *, today: date | None = None) -> int | None:
    try:
        version_date = datetime.strptime(version, "%Y.%m.%d").date()
    except ValueError:
        return None
    return ((today or date.today()) - version_date).days


def _version_match_from_output(output: str, *, name: str) -> re.Match[str] | None:
    if name == "yt-dlp":
        match = re.fullmatch(r"(\d+(?:\.\d+)+)", output)
        if match is not None:
            return match
    if name == "node":
        match = re.fullmatch(r"v?(\d+(?:\.\d+)+)", output)
        if match is not None:
            return match
    return re.search(
        rf"\b{re.escape(name)}\s+version\s+(?:n)?(\d+(?:\.\d+)+)", output, re.IGNORECASE
    )


def _version_from_output(output: str, *, name: str) -> tuple[int, ...] | None:
    match = _version_match_from_output(output, name=name)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def _normalized_version_text(output: str, *, name: str) -> str | None:
    match = _version_match_from_output(output, name=name)
    return match.group(1) if match else None


def _version_is_at_least(version: tuple[int, ...], minimum: tuple[int, ...]) -> bool:
    length = max(len(version), len(minimum))
    return version + (0,) * (length - len(version)) >= minimum + (0,) * (
        length - len(minimum)
    )


def _collect_runtime_tool_info(
    *,
    name: str,
    configured_binary: str,
    executable_binary: str | None = None,
    version_args: list[str] | None = None,
    minimum_version: tuple[int, ...] | None = None,
    timeout_seconds: float = 3.0,
) -> RuntimeToolInfo:
    executable_binary = executable_binary or configured_binary
    resolved_path = shutil.which(executable_binary)
    if not resolved_path:
        return RuntimeToolInfo(
            name,
            configured_binary,
            None,
            False,
            "missing",
            error="FileNotFoundError",
        )
    in_project_env = _is_in_project_env(resolved_path)
    try:
        completed = subprocess.run(
            [resolved_path, *(version_args or ["--version"])],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            env=build_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        return RuntimeToolInfo(
            name,
            configured_binary,
            resolved_path,
            False,
            "unavailable",
            in_project_env=in_project_env,
            error=f"Version check timed out after {timeout_seconds:g}s",
        )
    except Exception as exc:
        return RuntimeToolInfo(
            name,
            configured_binary,
            resolved_path,
            False,
            "unavailable",
            in_project_env=in_project_env,
            error=type(exc).__name__,
        )
    output = _sanitize_tool_output(completed.stdout) or _sanitize_tool_output(
        completed.stderr
    )
    normalized_version = _normalized_version_text(output, name=name)
    detected_version = _version_from_output(output, name=name)
    age = yt_dlp_version_age_days(output) if name == "yt-dlp" else None
    if completed.returncode != 0:
        stderr_line = _sanitize_tool_output(completed.stderr)
        return RuntimeToolInfo(
            name,
            configured_binary,
            resolved_path,
            False,
            "unavailable",
            in_project_env,
            "",
            None,
            None,
            error=stderr_line or f"SubprocessError({completed.returncode})",
        )
    minimum_version_text = (
        ".".join(map(str, minimum_version)) if minimum_version else None
    )
    if minimum_version and detected_version is None:
        return RuntimeToolInfo(
            name,
            configured_binary,
            resolved_path,
            True,
            "unknown_version",
            in_project_env,
            output,
            normalized_version,
            minimum_version=minimum_version_text,
            error=f"Could not determine version from output; cannot verify the supported minimum {minimum_version_text}",
        )
    if minimum_version and not _version_is_at_least(detected_version, minimum_version):
        return RuntimeToolInfo(
            name,
            configured_binary,
            resolved_path,
            True,
            "below_minimum_version",
            in_project_env,
            output,
            normalized_version,
            minimum_version=minimum_version_text,
            error=f"Version {output or 'unknown'} is below the supported minimum {minimum_version_text}",
        )
    return RuntimeToolInfo(
        name,
        configured_binary,
        resolved_path,
        True,
        "ok",
        in_project_env,
        output,
        normalized_version,
        age,
        minimum_version_text,
    )


def _collect_python_package_info(*, name: str) -> RuntimeToolInfo:
    try:
        installed_version = version(name)
    except PackageNotFoundError:
        return RuntimeToolInfo(
            name,
            name,
            None,
            False,
            "missing",
            error=f"Python package not installed: {name}",
        )
    return RuntimeToolInfo(
        name,
        name,
        None,
        True,
        "ok",
        True,
        installed_version,
        installed_version,
    )


def _discover_bgutil_http_provider() -> type | None:
    from yt_dlp import globals as yt_dlp_globals
    from yt_dlp.extractor.youtube.pot._registry import _pot_providers
    from yt_dlp.plugins import load_all_plugins

    with YT_DLP_PLUGIN_LOAD_LOCK:
        if not yt_dlp_globals.all_plugins_loaded.value:
            load_all_plugins()
    return next(
        (
            provider
            for provider in _pot_providers.value.values()
            if getattr(provider, "PROVIDER_NAME", None) == "bgutil:http"
        ),
        None,
    )


def _collect_bgutil_provider_plugin_info() -> RuntimeToolInfo:
    expected_version = fast_domain_config.assets.youtube_download_po_token_provider_version
    try:
        provider = _discover_bgutil_http_provider()
    except Exception as exc:
        return RuntimeToolInfo(
            "bgutil-ytdlp-pot-provider",
            "yt-dlp provider: bgutil:http",
            None,
            False,
            "unavailable",
            error=f"yt-dlp provider discovery failed: {exc.__class__.__name__}",
        )
    if provider is None:
        return RuntimeToolInfo(
            "bgutil-ytdlp-pot-provider",
            "yt-dlp provider: bgutil:http",
            None,
            False,
            "unavailable",
            error="yt-dlp did not discover the bgutil:http PO Token provider",
        )
    actual_version = str(getattr(provider, "PROVIDER_VERSION", ""))
    if actual_version != expected_version:
        return RuntimeToolInfo(
            "bgutil-ytdlp-pot-provider",
            "yt-dlp provider: bgutil:http",
            None,
            True,
            "version_mismatch",
            version=actual_version,
            normalized_version=actual_version or None,
            minimum_version=expected_version,
            error="Discovered provider version does not match the configured version",
        )
    return RuntimeToolInfo(
        "bgutil-ytdlp-pot-provider",
        "yt-dlp provider: bgutil:http",
        None,
        True,
        "ok",
        version=actual_version,
        normalized_version=actual_version,
        minimum_version=expected_version,
    )


def _collect_bgutil_provider_info() -> RuntimeToolInfo:
    assets = fast_domain_config.assets
    base_url = assets.youtube_download_po_token_provider_base_url
    display_base_url = redact_proxy_url(base_url)
    expected_version = assets.youtube_download_po_token_provider_version
    try:
        response = httpx.get(f"{base_url.rstrip('/')}/ping", timeout=5.0, trust_env=False)
        response.raise_for_status()
        payload = response.json()
        actual_version = str(payload.get("version", ""))
    except Exception as exc:
        return RuntimeToolInfo(
            "bgutil-ytdlp-pot-provider-server",
            display_base_url,
            None,
            False,
            "unavailable",
            error=f"Provider health check failed: {exc.__class__.__name__}",
        )
    if actual_version != expected_version:
        return RuntimeToolInfo(
            "bgutil-ytdlp-pot-provider-server",
            display_base_url,
            None,
            True,
            "version_mismatch",
            version=actual_version,
            normalized_version=actual_version or None,
            minimum_version=expected_version,
            error="Provider server version does not match the configured plugin version",
        )
    return RuntimeToolInfo(
        "bgutil-ytdlp-pot-provider-server",
        display_base_url,
        None,
        True,
        "ok",
        version=actual_version,
        normalized_version=actual_version,
        minimum_version=expected_version,
    )


def collect_verification_ffprobe_info() -> RuntimeToolInfo:
    return _collect_runtime_tool_info(
        name="ffprobe",
        configured_binary=fast_domain_config.assets.verification_ffprobe_binary,
        version_args=["-version"],
        minimum_version=FFMPEG_MINIMUM_VERSION,
    )


def _node_executable_from_runtime_spec(runtime_spec: str) -> str:
    prefix, separator, executable = runtime_spec.partition(":")
    if prefix == "node" and separator and executable:
        return executable
    return runtime_spec


def _youtube_tool_specs() -> list[dict[str, object]]:
    assets = fast_domain_config.assets
    return [
        {
            "name": "yt-dlp",
            "configured_binary": getattr(
                assets, "youtube_download_ytdlp_binary", "yt-dlp"
            ),
        },
        {
            "name": "node",
            "configured_binary": assets.youtube_download_js_runtime,
            "executable_binary": _node_executable_from_runtime_spec(
                assets.youtube_download_js_runtime
            ),
            "minimum_version": NODE_MINIMUM_VERSION,
        },
        {
            "name": "ffmpeg",
            "configured_binary": getattr(
                assets, "youtube_download_ffmpeg_binary", "ffmpeg"
            ),
            "version_args": ["-version"],
            "minimum_version": FFMPEG_MINIMUM_VERSION,
        },
        {
            "name": "ffprobe",
            "configured_binary": getattr(
                assets, "youtube_download_ffprobe_binary", "ffprobe"
            ),
            "version_args": ["-version"],
            "minimum_version": FFMPEG_MINIMUM_VERSION,
        },
    ]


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
    tools = [_collect_bgutil_provider_plugin_info(), _collect_bgutil_provider_info()]
    if not bypass_cache:
        cache.set_cached_po_token_provider_info(tools)
    return tools


def _youtube_download_po_token_provider_enabled() -> bool:
    return bool(
        getattr(
            fast_domain_config.assets, "youtube_download_po_token_provider_enabled", False
        )
    )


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


def collect_youtube_download_info(*, bypass_cache: bool = False) -> YoutubeDownloadInfo:
    cached = _cached_youtube_download_info(bypass_cache=bypass_cache)
    if cached is not None:
        return cached
    tools = [_collect_runtime_tool_info(**spec) for spec in _youtube_tool_specs()]
    tools.append(_collect_python_package_info(name="yt-dlp-ejs"))
    if _youtube_download_po_token_provider_enabled():
        tools.append(_collect_bgutil_provider_plugin_info())
        tools.append(_collect_bgutil_provider_info())
    return _finalize_youtube_download_info(tools, bypass_cache=bypass_cache)


async def collect_youtube_download_info_async(
    *, bypass_cache: bool = False
) -> YoutubeDownloadInfo:
    cached = _cached_youtube_download_info(bypass_cache=bypass_cache)
    if cached is not None:
        return cached
    tools = await asyncio.gather(
        *(
            asyncio.to_thread(_collect_runtime_tool_info, **spec)
            for spec in _youtube_tool_specs()
        )
    )
    ejs = await asyncio.to_thread(_collect_python_package_info, name="yt-dlp-ejs")
    tools = [*tools, ejs]
    if _youtube_download_po_token_provider_enabled():
        plugin, provider = await asyncio.gather(
            asyncio.to_thread(_collect_bgutil_provider_plugin_info),
            asyncio.to_thread(_collect_bgutil_provider_info),
        )
        tools.extend([plugin, provider])
    return _finalize_youtube_download_info(tools, bypass_cache=bypass_cache)
