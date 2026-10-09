from types import SimpleNamespace

import pytest


def test_runtime_tool_version_check_uses_allowlisted_environment(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setenv("FAST_DOMAIN_TEST_SECRET", "sentinel-secret")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy:8888")
    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/ffprobe")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="ffprobe version 8.1", stderr="")

    monkeypatch.setattr(runtime_tools.subprocess, "run", fake_run)

    info = runtime_tools._collect_runtime_tool_info(
        name="ffprobe",
        configured_binary="ffprobe",
        version_args=["-version"],
    )

    assert info.status == "ok"
    environment = calls[0][1]["env"]
    assert "FAST_DOMAIN_TEST_SECRET" not in environment
    assert "HTTP_PROXY" not in environment


def test_failed_runtime_tool_probe_sanitizes_stderr(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/ffprobe")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="failed to read C:\\private\\ffprobe.exe\r\n[SQL: SELECT secret]",
        ),
    )

    info = runtime_tools._collect_runtime_tool_info(
        name="ffprobe",
        configured_binary="ffprobe",
    )

    assert info.status == "unavailable"
    assert "C:\\private" not in info.error
    assert "SELECT secret" not in info.error
    assert "[PATH]" in info.error


@pytest.fixture(autouse=True)
def clear_youtube_download_info_cache():
    from fast_domain.info.cache import reset_info_caches

    reset_info_caches()
    yield
    reset_info_caches()


def test_runtime_info_requires_discovered_bgutil_provider(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        runtime_tools,
        "_collect_runtime_tool_info",
        lambda **spec: runtime_tools.RuntimeToolInfo(
            name=spec["name"], configured_binary="tool", resolved_path="/tool", available=True, status="ok"
        ),
    )
    monkeypatch.setattr(runtime_tools, "_discover_bgutil_http_provider", lambda: None)
    monkeypatch.setattr(
        runtime_tools,
        "_collect_bgutil_provider_info",
        lambda: runtime_tools.RuntimeToolInfo(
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

def test_bgutil_provider_discovery_loads_plugins_once(monkeypatch, capsys):
    from yt_dlp import globals as yt_dlp_globals
    from yt_dlp import plugins

    from fast_domain.info import runtime_tools

    load_calls = 0

    def load_all_plugins():
        nonlocal load_calls
        load_calls += 1
        yt_dlp_globals.all_plugins_loaded.value = True

    monkeypatch.setattr(yt_dlp_globals.all_plugins_loaded, "value", False)
    monkeypatch.setattr(plugins, "load_all_plugins", load_all_plugins)

    runtime_tools._discover_bgutil_http_provider()
    runtime_tools._discover_bgutil_http_provider()

    assert load_calls == 1
    assert capsys.readouterr().err == ""

def test_runtime_info_requires_matching_discovered_bgutil_provider_version(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        runtime_tools,
        "_collect_runtime_tool_info",
        lambda **spec: runtime_tools.RuntimeToolInfo(
            name=spec["name"], configured_binary="tool", resolved_path="/tool", available=True, status="ok"
        ),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_python_package_info",
        lambda *, name: runtime_tools.RuntimeToolInfo(
            name=name, configured_binary=name, resolved_path=None, available=True, status="ok"
        ),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_discover_bgutil_http_provider",
        lambda: type("Provider", (), {"PROVIDER_VERSION": "1.2.0"}),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_bgutil_provider_info",
        lambda: runtime_tools.RuntimeToolInfo(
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

def test_runtime_info_accepts_matching_discovered_bgutil_provider_version(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    expected_version = "1.3.2"
    monkeypatch.setattr(
        config.assets, "youtube_download_po_token_provider_version", expected_version
    )
    monkeypatch.setattr(
        runtime_tools,
        "_discover_bgutil_http_provider",
        lambda: SimpleNamespace(PROVIDER_VERSION=expected_version),
    )

    info = runtime_tools._collect_bgutil_provider_plugin_info()

    assert info.available
    assert info.status == "ok"
    assert info.version == expected_version
    assert info.normalized_version == expected_version
    assert info.minimum_version == expected_version

def test_bgutil_provider_info_reports_unreachable_server(monkeypatch):
    import httpx

    from fast_domain.info import runtime_tools

    monkeypatch.setattr(
        runtime_tools.httpx,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )

    info = runtime_tools._collect_bgutil_provider_info()

    assert info.status == "unavailable"
    assert info.error == "Provider health check failed: ConnectError"

def test_bgutil_provider_info_reports_server_version_mismatch(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(
        runtime_tools.httpx,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"version": "1.2.0"},
        ),
    )

    info = runtime_tools._collect_bgutil_provider_info()

    assert info.status == "version_mismatch"
    assert info.normalized_version == "1.2.0"

async def test_collect_youtube_download_info_async_includes_bgutil_provider(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        runtime_tools,
        "_collect_runtime_tool_info",
        lambda **spec: runtime_tools.RuntimeToolInfo(
            name=spec["name"],
            configured_binary="tool",
            resolved_path="/tool",
            available=True,
            status="ok",
        ),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_python_package_info",
        lambda *, name: runtime_tools.RuntimeToolInfo(
            name=name,
            configured_binary=name,
            resolved_path=None,
            available=True,
            status="ok",
        ),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_bgutil_provider_plugin_info",
        lambda: runtime_tools.RuntimeToolInfo(
            name="bgutil-ytdlp-pot-provider",
            configured_binary="yt-dlp provider: bgutil:http",
            resolved_path=None,
            available=True,
            status="ok",
        ),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_bgutil_provider_info",
        lambda: runtime_tools.RuntimeToolInfo(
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

def test_bgutil_provider_info_redacts_base_url_userinfo(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(
        config.assets,
        "youtube_download_po_token_provider_base_url",
        "http://user:secret@127.0.0.1:4416",
    )
    monkeypatch.setattr(
        runtime_tools.httpx,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"version": "1.3.2"},
        ),
    )

    info = runtime_tools._collect_bgutil_provider_info()

    assert info.configured_binary == "http://***@127.0.0.1:4416"
    assert "user" not in info.configured_binary
    assert "secret" not in info.configured_binary
