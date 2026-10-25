"""Caching and aggregation in `fast_domain.info.runtime_tools`.

The probes themselves are tested in `tests/unit_tests/ytdlp/test_probe.py`.
"""

from types import SimpleNamespace

import pytest

from fast_domain.ytdlp import probe
from fast_domain.ytdlp.probe import ToolStatus


def test_runtime_tool_version_check_uses_allowlisted_environment(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setenv("FAST_DOMAIN_TEST_SECRET", "sentinel-secret")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy:8888")
    monkeypatch.setattr(probe.shutil, "which", lambda _binary: "/usr/bin/ffprobe")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="ffprobe version 8.1", stderr="")

    monkeypatch.setattr(probe.subprocess, "run", fake_run)

    info = runtime_tools.collect_verification_ffprobe_info()

    assert info.status == "ok"
    environment = calls[0][1]["env"]
    assert "FAST_DOMAIN_TEST_SECRET" not in environment
    assert "HTTP_PROXY" not in environment


def test_collect_verification_ffprobe_info_converts_the_probe_result(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools
    from fast_domain.info.models import RuntimeToolInfo

    monkeypatch.setattr(config.assets, "verification_ffprobe_binary", "verify-ffprobe")
    seen = {}

    def fake_probe_ffprobe(binary, env):
        seen["binary"] = binary
        return ToolStatus(
            "ffprobe",
            binary,
            "/usr/bin/verify-ffprobe",
            True,
            "ok",
            False,
            "ffprobe version 8.1",
            "8.1",
            None,
            "6.1.1",
        )

    monkeypatch.setattr(runtime_tools, "probe_ffprobe", fake_probe_ffprobe)

    info = runtime_tools.collect_verification_ffprobe_info()

    assert seen["binary"] == "verify-ffprobe"
    assert info == RuntimeToolInfo(
        name="ffprobe",
        configured_binary="verify-ffprobe",
        resolved_path="/usr/bin/verify-ffprobe",
        available=True,
        status="ok",
        in_project_env=False,
        version="ffprobe version 8.1",
        normalized_version="8.1",
        version_age_days=None,
        minimum_version="6.1.1",
        error="",
    )


@pytest.fixture(autouse=True)
def clear_youtube_download_info_cache():
    from fast_domain.info.cache import reset_info_caches

    reset_info_caches()
    yield
    reset_info_caches()


def _ok_tool(**spec):
    return ToolStatus(
        name=spec["name"],
        configured_binary="tool",
        resolved_path="/tool",
        available=True,
        status="ok",
    )


def test_runtime_info_requires_discovered_bgutil_provider(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(probe, "probe_tool", _ok_tool)
    monkeypatch.setattr(probe, "_discover_bgutil_http_provider", lambda: None)
    monkeypatch.setattr(
        probe,
        "probe_bgutil_server",
        lambda settings: ToolStatus(
            name="bgutil-ytdlp-pot-provider-server",
            configured_binary="http://127.0.0.1:4416",
            resolved_path=None,
            available=True,
            status="ok",
            normalized_version="1.3.2",
        ),
    )

    info = runtime_tools.collect_youtube_download_info()

    assert info.status == "unavailable"
    plugin = next(tool for tool in info.tools if tool.name == "bgutil-ytdlp-pot-provider")
    assert plugin.status == "unavailable"
    assert "did not discover" in plugin.error


def test_runtime_info_requires_matching_discovered_bgutil_provider_version(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(probe, "probe_tool", _ok_tool)
    monkeypatch.setattr(
        probe,
        "probe_python_package",
        lambda *, name: ToolStatus(
            name=name, configured_binary=name, resolved_path=None, available=True, status="ok"
        ),
    )
    monkeypatch.setattr(
        probe,
        "_discover_bgutil_http_provider",
        lambda: type("Provider", (), {"PROVIDER_VERSION": "1.2.0"}),
    )
    monkeypatch.setattr(
        probe,
        "probe_bgutil_server",
        lambda settings: ToolStatus(
            name="bgutil-ytdlp-pot-provider-server",
            configured_binary="http://127.0.0.1:4416",
            resolved_path=None,
            available=True,
            status="ok",
            normalized_version="1.3.2",
        ),
    )

    info = runtime_tools.collect_youtube_download_info()

    assert info.status == "unavailable"
    plugin = next(tool for tool in info.tools if tool.name == "bgutil-ytdlp-pot-provider")
    assert plugin.status == "version_mismatch"
    assert "Discovered provider version" in plugin.error


async def test_collect_youtube_download_info_async_includes_bgutil_provider(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(probe, "probe_tool", _ok_tool)
    monkeypatch.setattr(
        probe,
        "probe_python_package",
        lambda *, name: ToolStatus(
            name=name,
            configured_binary=name,
            resolved_path=None,
            available=True,
            status="ok",
        ),
    )
    monkeypatch.setattr(
        probe,
        "probe_bgutil_plugin",
        lambda settings: ToolStatus(
            name="bgutil-ytdlp-pot-provider",
            configured_binary="yt-dlp provider: bgutil:http",
            resolved_path=None,
            available=True,
            status="ok",
        ),
    )
    monkeypatch.setattr(
        probe,
        "probe_bgutil_server",
        lambda settings: ToolStatus(
            name="bgutil-ytdlp-pot-provider-server",
            configured_binary="http://127.0.0.1:4416",
            resolved_path=None,
            available=True,
            status="ok",
        ),
    )

    info = await runtime_tools.collect_youtube_download_info_async()

    assert info.status == "ok"
    assert {tool.name for tool in info.tools} >= {
        "bgutil-ytdlp-pot-provider",
        "bgutil-ytdlp-pot-provider-server",
    }


def test_collect_youtube_download_info_omits_the_provider_when_disabled(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", False)
    monkeypatch.setattr(probe, "probe_tool", _ok_tool)
    monkeypatch.setattr(
        probe,
        "probe_python_package",
        lambda *, name: ToolStatus(name, name, None, True, "ok"),
    )

    info = runtime_tools.collect_youtube_download_info()

    assert [tool.name for tool in info.tools] == [
        "yt-dlp",
        "node",
        "ffmpeg",
        "ffprobe",
        "yt-dlp-ejs",
    ]


def test_collect_po_token_provider_info_is_cached_separately(monkeypatch):
    from fast_domain.info import runtime_tools

    calls = 0

    def fake_probe_po_token_provider(settings):
        nonlocal calls
        calls += 1
        return [
            ToolStatus("bgutil-ytdlp-pot-provider", "plugin", None, True, "ok"),
            ToolStatus("bgutil-ytdlp-pot-provider-server", "server", None, True, "ok"),
        ]

    monkeypatch.setattr(
        runtime_tools, "probe_po_token_provider", fake_probe_po_token_provider
    )

    first = runtime_tools.collect_po_token_provider_info()
    second = runtime_tools.collect_po_token_provider_info()
    refreshed = runtime_tools.collect_po_token_provider_info(bypass_cache=True)

    assert first is second
    assert refreshed is not first
    assert calls == 2
    assert [tool.name for tool in first] == [
        "bgutil-ytdlp-pot-provider",
        "bgutil-ytdlp-pot-provider-server",
    ]
