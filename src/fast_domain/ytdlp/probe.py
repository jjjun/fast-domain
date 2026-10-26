"""Runtime probes for the external tools yt-dlp downloads depend on.

Every probe is uncached and takes its inputs as arguments. Callers own
caching, the child environment and any conversion to their own report types.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import httpx

from fast_domain.redaction import redact_proxy_url, redact_sensitive_text
from fast_domain.ytdlp.settings import YtdlpSettings

YT_DLP_STALE_VERSION_DAYS = 90
FFMPEG_MINIMUM_VERSION: tuple[int, ...] | None = (6, 1, 1)
NODE_MINIMUM_VERSION: tuple[int, ...] = (22, 0, 0)
YT_DLP_PLUGIN_LOAD_LOCK = threading.Lock()
_ABSOLUTE_PATH_PATTERN = re.compile(r"(?<![\w:])(?:[A-Za-z]:[\\/]|\\\\|/)[^\r\n\t\"'<>|]+")


@dataclass
class ToolStatus:
    """The outcome of probing one external tool or plugin."""

    name: str
    configured_binary: str
    resolved_path: str | None
    available: bool
    status: str
    in_project_env: bool = False
    version: str = ""
    normalized_version: str | None = None
    version_age_days: int | None = None
    minimum_version: str | None = None
    error: str = ""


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


def probe_tool(
    *,
    name: str,
    configured_binary: str,
    env: Mapping[str, str],
    executable_binary: str | None = None,
    version_args: list[str] | None = None,
    minimum_version: tuple[int, ...] | None = None,
    timeout_seconds: float = 3.0,
) -> ToolStatus:
    """Run `<binary> --version` (or `version_args`) with `env` and judge the result."""
    executable_binary = executable_binary or configured_binary
    resolved_path = shutil.which(executable_binary)
    if not resolved_path:
        return ToolStatus(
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
            env=env,
        )
    except subprocess.TimeoutExpired:
        return ToolStatus(
            name,
            configured_binary,
            resolved_path,
            False,
            "unavailable",
            in_project_env=in_project_env,
            error=f"Version check timed out after {timeout_seconds:g}s",
        )
    except Exception as exc:
        return ToolStatus(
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
        return ToolStatus(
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
        return ToolStatus(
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
        return ToolStatus(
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
    return ToolStatus(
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


def probe_python_package(*, name: str) -> ToolStatus:
    try:
        installed_version = version(name)
    except PackageNotFoundError:
        return ToolStatus(
            name,
            name,
            None,
            False,
            "missing",
            error=f"Python package not installed: {name}",
        )
    return ToolStatus(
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


def probe_bgutil_plugin(settings: YtdlpSettings) -> ToolStatus:
    """Check that yt-dlp discovered the bgutil:http provider at the expected version."""
    expected_version = settings.po_token_provider_version
    try:
        provider = _discover_bgutil_http_provider()
    except Exception as exc:
        return ToolStatus(
            "bgutil-ytdlp-pot-provider",
            "yt-dlp provider: bgutil:http",
            None,
            False,
            "unavailable",
            error=f"yt-dlp provider discovery failed: {exc.__class__.__name__}",
        )
    if provider is None:
        return ToolStatus(
            "bgutil-ytdlp-pot-provider",
            "yt-dlp provider: bgutil:http",
            None,
            False,
            "unavailable",
            error="yt-dlp did not discover the bgutil:http PO Token provider",
        )
    actual_version = str(getattr(provider, "PROVIDER_VERSION", ""))
    if actual_version != expected_version:
        return ToolStatus(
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
    return ToolStatus(
        "bgutil-ytdlp-pot-provider",
        "yt-dlp provider: bgutil:http",
        None,
        True,
        "ok",
        version=actual_version,
        normalized_version=actual_version,
        minimum_version=expected_version,
    )


def probe_bgutil_server(settings: YtdlpSettings) -> ToolStatus:
    """Ping the bgutil provider server and compare its version."""
    base_url = settings.po_token_provider_base_url
    display_base_url = redact_proxy_url(base_url)
    expected_version = settings.po_token_provider_version
    if settings.po_token_provider_base_url_has_userinfo:
        # The download client refuses this URL, so do not report the server
        # ready and do not send the credentials anywhere.
        return ToolStatus(
            "bgutil-ytdlp-pot-provider-server",
            display_base_url,
            None,
            False,
            "unavailable",
            error="Provider base URL must not contain credentials",
        )
    try:
        response = httpx.get(f"{base_url.rstrip('/')}/ping", timeout=5.0, trust_env=False)
        response.raise_for_status()
        payload = response.json()
        actual_version = str(payload.get("version", ""))
    except Exception as exc:
        return ToolStatus(
            "bgutil-ytdlp-pot-provider-server",
            display_base_url,
            None,
            False,
            "unavailable",
            error=f"Provider health check failed: {exc.__class__.__name__}",
        )
    if actual_version != expected_version:
        return ToolStatus(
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
    return ToolStatus(
        "bgutil-ytdlp-pot-provider-server",
        display_base_url,
        None,
        True,
        "ok",
        version=actual_version,
        normalized_version=actual_version,
        minimum_version=expected_version,
    )


def probe_ffprobe(binary: str, env: Mapping[str, str]) -> ToolStatus:
    return probe_tool(
        name="ffprobe",
        configured_binary=binary,
        env=env,
        version_args=["-version"],
        minimum_version=FFMPEG_MINIMUM_VERSION,
    )


def _node_executable_from_runtime_spec(runtime_spec: str) -> str:
    prefix, separator, executable = runtime_spec.partition(":")
    if prefix == "node" and separator and executable:
        return executable
    return runtime_spec


def _youtube_tool_specs(settings: YtdlpSettings) -> list[dict[str, object]]:
    return [
        {
            "name": "yt-dlp",
            "configured_binary": settings.ytdlp_binary,
        },
        {
            "name": "node",
            "configured_binary": settings.js_runtime,
            "executable_binary": _node_executable_from_runtime_spec(
                settings.js_runtime
            ),
            "minimum_version": NODE_MINIMUM_VERSION,
        },
        {
            "name": "ffmpeg",
            "configured_binary": settings.ffmpeg_binary,
            "version_args": ["-version"],
            "minimum_version": FFMPEG_MINIMUM_VERSION,
        },
        {
            "name": "ffprobe",
            "configured_binary": settings.ffprobe_binary,
            "version_args": ["-version"],
            "minimum_version": FFMPEG_MINIMUM_VERSION,
        },
    ]


def probe_po_token_provider(settings: YtdlpSettings) -> list[ToolStatus]:
    """Probe PO Token provider readiness only (plugin discovery + `/ping`)."""
    return [probe_bgutil_plugin(settings), probe_bgutil_server(settings)]


def youtube_probes(
    settings: YtdlpSettings, env: Mapping[str, str]
) -> list[Callable[[], ToolStatus]]:
    """Zero-argument probes for every tool a YouTube download needs, in report order.

    Each probe is independent, so an async caller can run them concurrently in
    worker threads; `probe_youtube_tools` runs them one after another.
    """
    probes: list[Callable[[], ToolStatus]] = [
        partial(probe_tool, env=env, **spec) for spec in _youtube_tool_specs(settings)
    ]
    probes.append(partial(probe_python_package, name="yt-dlp-ejs"))
    if settings.po_token_provider_enabled:
        probes.append(partial(probe_bgutil_plugin, settings))
        probes.append(partial(probe_bgutil_server, settings))
    return probes


def probe_youtube_tools(
    settings: YtdlpSettings, env: Mapping[str, str]
) -> list[ToolStatus]:
    return [probe() for probe in youtube_probes(settings, env)]
