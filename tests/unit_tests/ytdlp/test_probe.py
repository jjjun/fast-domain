from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from fast_domain.ytdlp import probe
from fast_domain.ytdlp.probe import (
    FFMPEG_MINIMUM_VERSION,
    NODE_MINIMUM_VERSION,
    YT_DLP_STALE_VERSION_DAYS,
    ToolStatus,
    probe_bgutil_plugin,
    probe_bgutil_server,
    probe_ffprobe,
    probe_po_token_provider,
    probe_python_package,
    probe_tool,
    probe_youtube_tools,
    youtube_probes,
    yt_dlp_version_age_days,
)
from fast_domain.ytdlp.settings import YtdlpSettings


def _patch_tool(monkeypatch, *, which, run):
    monkeypatch.setattr(probe.shutil, "which", which)
    monkeypatch.setattr(probe.subprocess, "run", run)


def _completed(stdout="", stderr="", returncode=0):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_probe_tool_passes_the_given_environment_to_the_child(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return _completed(stdout="ffprobe version 8.1")

    _patch_tool(monkeypatch, which=lambda _binary: "/usr/bin/ffprobe", run=fake_run)
    env = {"PATH": "/usr/bin"}

    info = probe_tool(
        name="ffprobe",
        configured_binary="ffprobe",
        env=env,
        version_args=["-version"],
    )

    assert info.status == "ok"
    assert calls[0][0] == ["/usr/bin/ffprobe", "-version"]
    assert calls[0][1]["env"] is env


def test_failed_tool_probe_sanitizes_stderr(monkeypatch):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/ffprobe",
        run=lambda *_args, **_kwargs: _completed(
            stderr="failed to read C:\\private\\ffprobe.exe\r\n[SQL: SELECT secret]",
            returncode=1,
        ),
    )

    info = probe_tool(name="ffprobe", configured_binary="ffprobe", env={})

    assert info.status == "unavailable"
    assert "C:\\private" not in info.error
    assert "SELECT secret" not in info.error
    assert "[PATH]" in info.error


def test_probe_tool_reports_a_missing_binary(monkeypatch):
    monkeypatch.setattr(probe.shutil, "which", lambda _binary: None)

    info = probe_tool(name="tool", configured_binary="tool", env={})

    assert info == ToolStatus(
        "tool", "tool", None, False, "missing", error="FileNotFoundError"
    )


def test_probe_tool_reports_project_environment(monkeypatch):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "C:/project/.venv/Scripts/tool.exe",
        run=lambda *_args, **_kwargs: _completed(stdout="1.0"),
    )
    monkeypatch.setattr(probe.sys, "prefix", "C:/project/.venv")

    info = probe_tool(name="tool", configured_binary="tool", env={})

    assert info.in_project_env is True


def test_probe_tool_reports_version_below_supported_floor(monkeypatch):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/ffmpeg",
        run=lambda *_args, **_kwargs: _completed(stdout="ffmpeg version 5.1.6"),
    )

    info = probe_tool(
        name="ffmpeg",
        configured_binary="ffmpeg",
        env={},
        minimum_version=(6, 1, 1),
    )

    assert info.available is True
    assert info.status == "below_minimum_version"
    assert info.minimum_version == "6.1.1"
    assert info.version == "ffmpeg version 5.1.6"
    assert info.normalized_version == "5.1.6"


@pytest.mark.parametrize(
    ("output", "expected_status"),
    [
        ("ffmpeg version 8.1-essentials_build-www.gyan.dev", "ok"),
        ("ffmpeg version 6.1.1-3ubuntu5", "ok"),
        ("ffmpeg version 6.1.0-3ubuntu5", "below_minimum_version"),
        ("ffmpeg version N-113306-g1f2e3d4", "unknown_version"),
    ],
)
def test_probe_tool_enforces_declared_ffmpeg_floor(
    monkeypatch, output, expected_status
):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/ffmpeg",
        run=lambda *_args, **_kwargs: _completed(stdout=output),
    )

    info = probe_tool(
        name="ffmpeg",
        configured_binary="ffmpeg",
        env={},
        minimum_version=FFMPEG_MINIMUM_VERSION,
    )

    assert FFMPEG_MINIMUM_VERSION == (6, 1, 1)
    assert info.status == expected_status
    assert info.minimum_version == "6.1.1"


def test_node_minimum_version_is_22():
    assert NODE_MINIMUM_VERSION == (22, 0, 0)


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("ffmpeg version 8.1-essentials_build-www.gyan.dev", (8, 1)),
        ("ffmpeg version 6.1.1-3ubuntu5", (6, 1, 1)),
        ("ffmpeg version n4.4.2-0ubuntu0.22.04.1", (4, 4, 2)),
        ("ffmpeg version N-113306-g1f2e3d4", None),
    ],
)
def test_version_from_output_parses_ffmpeg_version_formats(output, expected):
    assert probe._version_from_output(output, name="ffmpeg") == expected


def test_probe_tool_reports_unknown_version(monkeypatch):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/ffmpeg",
        run=lambda *_args, **_kwargs: _completed(
            stdout="ffmpeg version N-113306-g1f2e3d4"
        ),
    )

    info = probe_tool(
        name="ffmpeg",
        configured_binary="ffmpeg",
        env={},
        minimum_version=(6, 1, 1),
    )

    assert info.available is True
    assert info.status == "unknown_version"
    assert info.minimum_version == "6.1.1"
    assert info.version == "ffmpeg version N-113306-g1f2e3d4"
    assert info.normalized_version is None
    assert "cannot verify" in info.error


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (
            "ffmpeg version 6.1.1-3ubuntu5 Copyright (c) 2000-2023 the FFmpeg developers",
            "6.1.1",
        ),
        ("ffmpeg version n4.4.2-0ubuntu0.22.04.1", "4.4.2"),
        ("ffprobe version n6.1.1-3ubuntu5", "6.1.1"),
    ],
)
def test_probe_tool_normalizes_supported_versions(monkeypatch, output, expected):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/tool",
        run=lambda *_args, **_kwargs: _completed(stdout=output),
    )

    name = output.split()[0]
    info = probe_tool(name=name, configured_binary=name, env={})

    assert info.version == output
    assert info.normalized_version == expected


def test_probe_tool_preserves_zero_padded_ytdlp_version(monkeypatch):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/yt-dlp",
        run=lambda *_args, **_kwargs: _completed(stdout="2026.07.04"),
    )

    info = probe_tool(name="yt-dlp", configured_binary="yt-dlp", env={})

    assert info.version == "2026.07.04"
    assert info.normalized_version == "2026.07.04"


def test_probe_tool_normalizes_anchored_ytdlp_version(monkeypatch):
    output = "yt-dlp version 2026.07.04"
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/yt-dlp",
        run=lambda *_args, **_kwargs: _completed(stdout=output),
    )

    info = probe_tool(name="yt-dlp", configured_binary="yt-dlp", env={})

    assert info.version == output
    assert info.normalized_version == "2026.07.04"


def test_yt_dlp_version_age_days():
    assert yt_dlp_version_age_days("2026.07.04", today=date(2026, 7, 14)) == 10
    assert yt_dlp_version_age_days("not-a-date") is None
    assert YT_DLP_STALE_VERSION_DAYS == 90


def test_probe_python_package_reports_a_missing_package(monkeypatch):
    def missing(_name):
        raise probe.PackageNotFoundError

    monkeypatch.setattr(probe, "version", missing)

    info = probe_python_package(name="yt-dlp-ejs")

    assert info.status == "missing"
    assert info.error == "Python package not installed: yt-dlp-ejs"


def test_probe_ffprobe_applies_the_ffmpeg_floor(monkeypatch):
    _patch_tool(
        monkeypatch,
        which=lambda _binary: "/usr/bin/ffprobe",
        run=lambda *_args, **_kwargs: _completed(stdout="ffprobe version 5.0"),
    )

    info = probe_ffprobe("ffprobe", {})

    assert info.name == "ffprobe"
    assert info.status == "below_minimum_version"
    assert info.minimum_version == "6.1.1"


def test_bgutil_provider_discovery_loads_plugins_once(monkeypatch, capsys):
    from yt_dlp import globals as yt_dlp_globals
    from yt_dlp import plugins

    load_calls = 0

    def load_all_plugins():
        nonlocal load_calls
        load_calls += 1
        yt_dlp_globals.all_plugins_loaded.value = True

    monkeypatch.setattr(yt_dlp_globals.all_plugins_loaded, "value", False)
    monkeypatch.setattr(plugins, "load_all_plugins", load_all_plugins)

    probe._discover_bgutil_http_provider()
    probe._discover_bgutil_http_provider()

    assert load_calls == 1
    assert capsys.readouterr().err == ""


def test_bgutil_plugin_requires_a_discovered_provider(monkeypatch):
    monkeypatch.setattr(probe, "_discover_bgutil_http_provider", lambda: None)

    info = probe_bgutil_plugin(YtdlpSettings())

    assert info.status == "unavailable"
    assert "did not discover" in info.error


def test_bgutil_plugin_reports_discovery_failure(monkeypatch):
    def broken():
        raise ImportError("boom")

    monkeypatch.setattr(probe, "_discover_bgutil_http_provider", broken)

    info = probe_bgutil_plugin(YtdlpSettings())

    assert info.status == "unavailable"
    assert info.error == "yt-dlp provider discovery failed: ImportError"


def test_bgutil_plugin_requires_matching_discovered_version(monkeypatch):
    monkeypatch.setattr(
        probe,
        "_discover_bgutil_http_provider",
        lambda: type("Provider", (), {"PROVIDER_VERSION": "1.2.0"}),
    )

    info = probe_bgutil_plugin(YtdlpSettings(po_token_provider_version="1.3.2"))

    assert info.status == "version_mismatch"
    assert info.version == "1.2.0"
    assert info.minimum_version == "1.3.2"
    assert "Discovered provider version" in info.error


def test_bgutil_plugin_accepts_matching_discovered_version(monkeypatch):
    expected_version = "1.3.2"
    monkeypatch.setattr(
        probe,
        "_discover_bgutil_http_provider",
        lambda: SimpleNamespace(PROVIDER_VERSION=expected_version),
    )

    info = probe_bgutil_plugin(
        YtdlpSettings(po_token_provider_version=expected_version)
    )

    assert info.available
    assert info.status == "ok"
    assert info.version == expected_version
    assert info.normalized_version == expected_version
    assert info.minimum_version == expected_version


def test_bgutil_server_reports_unreachable_server(monkeypatch):
    monkeypatch.setattr(
        probe.httpx,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )

    info = probe_bgutil_server(YtdlpSettings())

    assert info.status == "unavailable"
    assert info.error == "Provider health check failed: ConnectError"


def test_bgutil_server_reports_version_mismatch(monkeypatch):
    monkeypatch.setattr(
        probe.httpx,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"version": "1.2.0"},
        ),
    )

    info = probe_bgutil_server(YtdlpSettings())

    assert info.status == "version_mismatch"
    assert info.normalized_version == "1.2.0"


def test_bgutil_server_redacts_base_url_userinfo(monkeypatch):
    monkeypatch.setattr(
        probe.httpx,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"version": "1.3.2"},
        ),
    )

    info = probe_bgutil_server(
        YtdlpSettings(po_token_provider_base_url="http://user:secret@127.0.0.1:4416")
    )

    assert info.configured_binary == "http://***@127.0.0.1:4416"
    assert "user" not in info.configured_binary
    assert "secret" not in info.configured_binary


def test_bgutil_server_refuses_base_url_userinfo_without_sending_a_request(monkeypatch):
    def fail_get(*_args, **_kwargs):
        raise AssertionError("the probe must not send the credentials")

    monkeypatch.setattr(probe.httpx, "get", fail_get)

    info = probe_bgutil_server(
        YtdlpSettings(po_token_provider_base_url="http://user:secret@127.0.0.1:4416")
    )

    assert info.status == "unavailable"
    assert not info.available
    assert info.configured_binary == "http://***@127.0.0.1:4416"
    assert info.error == "Provider base URL must not contain credentials"
    assert "secret" not in info.error


def test_probe_po_token_provider_reports_plugin_then_server(monkeypatch):
    monkeypatch.setattr(
        probe,
        "probe_bgutil_plugin",
        lambda settings: ToolStatus("plugin", "plugin", None, True, "ok"),
    )
    monkeypatch.setattr(
        probe,
        "probe_bgutil_server",
        lambda settings: ToolStatus("server", "server", None, True, "ok"),
    )

    tools = probe_po_token_provider(YtdlpSettings())

    assert [tool.name for tool in tools] == ["plugin", "server"]


def _stub_probes(monkeypatch):
    monkeypatch.setattr(
        probe,
        "probe_tool",
        lambda **spec: ToolStatus(
            spec["name"], spec["configured_binary"], None, True, "ok"
        ),
    )
    monkeypatch.setattr(
        probe,
        "probe_python_package",
        lambda *, name: ToolStatus(name, name, None, True, "ok"),
    )
    monkeypatch.setattr(
        probe,
        "probe_bgutil_plugin",
        lambda settings: ToolStatus("bgutil-plugin", "plugin", None, True, "ok"),
    )
    monkeypatch.setattr(
        probe,
        "probe_bgutil_server",
        lambda settings: ToolStatus("bgutil-server", "server", None, True, "ok"),
    )


def test_probe_youtube_tools_reports_tools_then_ejs(monkeypatch):
    _stub_probes(monkeypatch)

    tools = probe_youtube_tools(YtdlpSettings(), {})

    assert [tool.name for tool in tools] == [
        "yt-dlp",
        "node",
        "ffmpeg",
        "ffprobe",
        "yt-dlp-ejs",
    ]


def test_probe_youtube_tools_adds_the_provider_when_enabled(monkeypatch):
    _stub_probes(monkeypatch)

    tools = probe_youtube_tools(YtdlpSettings(po_token_provider_enabled=True), {})

    assert [tool.name for tool in tools][-2:] == ["bgutil-plugin", "bgutil-server"]


def test_youtube_probes_resolve_binaries_from_settings(monkeypatch):
    calls = []

    def fake_probe_tool(**spec):
        calls.append(spec)
        return ToolStatus(spec["name"], spec["configured_binary"], None, True, "ok")

    monkeypatch.setattr(probe, "probe_tool", fake_probe_tool)
    env = {"PATH": "/usr/bin"}
    settings = YtdlpSettings(
        ytdlp_binary="my-yt-dlp",
        js_runtime="node:/opt/node/bin/node",
        ffmpeg_binary="my-ffmpeg",
        ffprobe_binary="my-ffprobe",
    )

    for run_probe in youtube_probes(settings, env)[:4]:
        run_probe()

    assert [(c["name"], c["configured_binary"]) for c in calls] == [
        ("yt-dlp", "my-yt-dlp"),
        ("node", "node:/opt/node/bin/node"),
        ("ffmpeg", "my-ffmpeg"),
        ("ffprobe", "my-ffprobe"),
    ]
    assert calls[1]["executable_binary"] == "/opt/node/bin/node"
    assert calls[1]["minimum_version"] == NODE_MINIMUM_VERSION
    assert all(call["env"] is env for call in calls)
