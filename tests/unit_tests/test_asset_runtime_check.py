from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError


@pytest.fixture(autouse=True)
def clear_youtube_download_info_cache():
    from fast_domain.info.cache import reset_info_caches

    reset_info_caches()
    yield
    reset_info_caches()


def test_parse_asset_ids_accepts_csv() -> None:
    from fast_domain.assets.manual_tests.asset_runtime_check import _parse_asset_ids

    assert _parse_asset_ids("1, 2,3") == [1, 2, 3]
    assert _parse_asset_ids("") == []


def test_parse_asset_ids_rejects_non_positive() -> None:
    from fast_domain.assets.manual_tests.asset_runtime_check import _parse_asset_ids

    try:
        _parse_asset_ids("0")
    except ValueError as exc:
        assert "positive integers" in str(exc)
    else:
        raise AssertionError("Expected ValueError")


def test_ensure_runtime_hook_env_sets_default(monkeypatch) -> None:
    from fast_domain.assets.manual_tests.asset_runtime_check import (
        DEFAULT_RUNTIME_CONFIG_HOOK,
        _ensure_runtime_hook_env,
    )

    monkeypatch.delenv("CONFIG_HOOK", raising=False)

    hook_path = _ensure_runtime_hook_env()

    assert hook_path == DEFAULT_RUNTIME_CONFIG_HOOK


def test_ensure_runtime_hook_env_keeps_existing_value(monkeypatch) -> None:
    from fast_domain.assets.manual_tests.asset_runtime_check import (
        _ensure_runtime_hook_env,
    )

    monkeypatch.setenv("CONFIG_HOOK", "custom.module:hook")

    assert _ensure_runtime_hook_env() == "custom.module:hook"


def test_ensure_runtime_hook_env_replaces_default_project_hook(monkeypatch) -> None:
    from fast_domain.assets.manual_tests.asset_runtime_check import (
        DEFAULT_RUNTIME_CONFIG_HOOK,
        _ensure_runtime_hook_env,
    )

    monkeypatch.setenv("CONFIG_HOOK", "fast_domain.config_hook:hook_config")

    assert _ensure_runtime_hook_env() == DEFAULT_RUNTIME_CONFIG_HOOK


def test_print_runtime_info_shows_ffprobe_resolution(monkeypatch, capsys):
    from fast_domain.assets.manual_tests import asset_runtime_check

    fake_config = SimpleNamespace(
        data_path="C:/tmp/data",
        assets=SimpleNamespace(
            verification_ffprobe_binary="ffprobe",
            purge_retention_days=3,
        ),
        files=SimpleNamespace(resolve_upload_path=lambda _data_path: "C:/tmp/data/uploads"),
    )
    runtime = SimpleNamespace(
        config=fake_config,
        collect_verification_ffprobe_info=lambda: SimpleNamespace(
            configured_binary="ffprobe",
            resolved_path="C:/ffprobe.exe",
            version="ffprobe version 8.1",
        ),
        collect_youtube_download_info=lambda: SimpleNamespace(
            enabled=True,
            tools=[
                SimpleNamespace(
                    name="yt-dlp",
                    configured_binary="yt-dlp",
                    resolved_path="C:/yt-dlp.exe",
                    version="2026.07.01",
                    in_project_env=True,
                    available=True,
                    version_age_days=None,
                ),
                SimpleNamespace(
                    name="ffmpeg",
                    configured_binary="ffmpeg",
                    resolved_path="C:/ffmpeg.exe",
                    version="ffmpeg version 8.1",
                    in_project_env=False,
                    available=True,
                    version_age_days=None,
                ),
                SimpleNamespace(
                    name="ffprobe",
                    configured_binary="ffprobe",
                    resolved_path="C:/ffprobe.exe",
                    version="ffprobe version 8.1",
                    in_project_env=False,
                    available=True,
                    version_age_days=None,
                ),
            ],
        ),
    )

    monkeypatch.setattr(asset_runtime_check, "_get_runtime_context", lambda: runtime)
    monkeypatch.setattr(
        asset_runtime_check,
        "_ensure_runtime_hook_env",
        lambda: "fast_domain.config_hook:hook_config_runtime_check",
    )

    asset_runtime_check.print_runtime_info()
    out = capsys.readouterr().out

    assert "[Asset Runtime]" in out
    assert "config_hook         : fast_domain.config_hook:hook_config_runtime_check" in out
    assert "ffprobe_resolved    : C:/ffprobe.exe" in out
    assert "ffprobe_version     : ffprobe version 8.1" in out


def test_print_runtime_info_shows_ytdlp_version(monkeypatch, capsys):
    from fast_domain.assets.manual_tests import asset_runtime_check

    fake_config = SimpleNamespace(
        data_path="C:/tmp/data",
        assets=SimpleNamespace(
            verification_ffprobe_binary="ffprobe",
            youtube_download_enabled=True,
            youtube_download_ytdlp_binary="yt-dlp",
            youtube_download_ffmpeg_binary="ffmpeg",
            purge_retention_days=3,
        ),
        files=SimpleNamespace(resolve_upload_path=lambda _data_path: "C:/tmp/data/uploads"),
    )
    monkeypatch.setattr(
        asset_runtime_check,
        "_get_runtime_context",
        lambda: SimpleNamespace(
            config=fake_config,
            collect_verification_ffprobe_info=lambda: SimpleNamespace(
                configured_binary="ffprobe",
                resolved_path="C:/ffprobe.exe",
                version="ffprobe version 8.1",
            ),
            collect_youtube_download_info=lambda: SimpleNamespace(
                enabled=True,
                tools=[
                    SimpleNamespace(
                        name=name,
                        configured_binary=name,
                        resolved_path=f"C:/{name}.exe",
                        version="2026.07.01" if name == "yt-dlp" else f"{name} version 8.1",
                        in_project_env=name == "yt-dlp",
                        available=True,
                        version_age_days=None,
                    )
                    for name in ("yt-dlp", "ffmpeg", "ffprobe")
                ],
            ),
        ),
    )

    asset_runtime_check.print_runtime_info()

    assert "yt_dlp_version      : 2026.07.01" in capsys.readouterr().out


def test_print_runtime_info_as_json(monkeypatch, capsys):
    from fast_domain.assets.manual_tests import asset_runtime_check
    from fast_domain.info.service import RuntimeToolInfo, YoutubeDownloadInfo

    runtime = SimpleNamespace(
        config=SimpleNamespace(assets=SimpleNamespace()),
        collect_youtube_download_info=lambda: YoutubeDownloadInfo(
            enabled=True,
            status="ok",
            tools=[
                RuntimeToolInfo(
                    name="ffmpeg",
                    configured_binary="ffmpeg",
                    resolved_path="/usr/bin/ffmpeg",
                    available=True,
                    status="ok",
                    in_project_env=False,
                    version="ffmpeg version 8.1",
                    normalized_version="8.1",
                )
            ],
        ),
    )
    monkeypatch.setattr(asset_runtime_check, "_get_runtime_context", lambda: runtime)

    asset_runtime_check.print_runtime_info(json_output=True)

    assert json.loads(capsys.readouterr().out) == {
        "enabled": True,
        "status": "ok",
        "tools": [
            {
                "name": "ffmpeg",
                "configured_binary": "ffmpeg",
                "resolved_path": "/usr/bin/ffmpeg",
                "available": True,
                "status": "ok",
                "in_project_env": False,
                "version": "ffmpeg version 8.1",
                "normalized_version": "8.1",
                "version_age_days": None,
                "minimum_version": None,
                "error": "",
            }
        ]
    }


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


def test_print_runtime_info_reports_verification_and_youtube_ffprobe(monkeypatch, capsys):
    from fast_domain.assets.manual_tests import asset_runtime_check

    runtime = SimpleNamespace(
        config=SimpleNamespace(
            data_path="C:/tmp/data",
            assets=SimpleNamespace(purge_retention_days=3),
            files=SimpleNamespace(resolve_upload_path=lambda _data_path: "C:/tmp/data/uploads"),
        ),
        collect_verification_ffprobe_info=lambda: SimpleNamespace(
            configured_binary="verify-ffprobe",
            resolved_path="C:/verify-ffprobe.exe",
            version="ffprobe version verify",
        ),
        collect_youtube_download_info=lambda: SimpleNamespace(
            enabled=True,
            tools=[
                SimpleNamespace(
                    name="yt-dlp",
                    configured_binary="yt-dlp",
                    resolved_path="C:/yt-dlp.exe",
                    version="2026.04.01",
                    version_age_days=111,
                ),
                SimpleNamespace(
                    name="ffmpeg",
                    configured_binary="ffmpeg",
                    resolved_path="C:/ffmpeg.exe",
                    version="ffmpeg version 8.1",
                    version_age_days=None,
                ),
                SimpleNamespace(
                    name="ffprobe",
                    configured_binary="youtube-ffprobe",
                    resolved_path="C:/youtube-ffprobe.exe",
                    version="ffprobe version youtube",
                    version_age_days=None,
                ),
            ],
        ),
        yt_dlp_stale_version_days=90,
    )
    monkeypatch.setattr(asset_runtime_check, "_get_runtime_context", lambda: runtime)

    asset_runtime_check.print_runtime_info()

    out = capsys.readouterr().out
    assert "ffprobe_binary      : verify-ffprobe" in out
    assert "yt_ffprobe_binary   : youtube-ffprobe" in out
    assert "yt-dlp is 111 days old; update it before YouTube downloads" in out


def test_collect_assets_filters_non_file_backed(monkeypatch):
    from fast_domain.assets.manual_tests import asset_runtime_check

    class FakeQuery:
        def order_by(self, *_args, **_kwargs):
            return self

        def filter(self, *_args, **_kwargs):
            return self

        def all(self):
            return [
                SimpleNamespace(
                    id=1,
                    type=SimpleNamespace(value="image"),
                    title="thumb",
                    storage_path="assets/general/thumb.jpg",
                    deleted_at=None,
                    verification_status=SimpleNamespace(value="not_required"),
                ),
                SimpleNamespace(
                    id=2,
                    type=SimpleNamespace(value="link"),
                    title="link",
                    storage_path="",
                    deleted_at=None,
                    verification_status=SimpleNamespace(value="not_required"),
                ),
            ]

    class FakeSession:
        def query(self, *_args, **_kwargs):
            return FakeQuery()

    class FakeTransaction:
        def __enter__(self):
            return FakeSession()

        def __exit__(self, exc_type, exc, tb):
            return False

    runtime = SimpleNamespace(
        asset_item_model=SimpleNamespace(
            id=SimpleNamespace(asc=lambda: "id_asc"),
            deleted_at=SimpleNamespace(is_=lambda _value: "deleted_filter"),
        ),
        get_reusable_sync_transaction=lambda: FakeTransaction(),
    )

    monkeypatch.setattr(asset_runtime_check, "_get_runtime_context", lambda: runtime)

    rows = asset_runtime_check._collect_assets(include_deleted=False, only_file_backed=True)

    assert len(rows) == 1
    assert rows[0].asset_id == 1


def test_run_bootstrap_creates_schema(monkeypatch, capsys) -> None:
    from fast_domain.assets.manual_tests import asset_runtime_check

    calls: list[object] = []

    class FakeEngine:
        def dispose(self) -> None:
            calls.append("dispose")

    engine = FakeEngine()
    bootstrap = SimpleNamespace(
        base=SimpleNamespace(
            metadata=SimpleNamespace(create_all=lambda bind: calls.append(bind))
        ),
        get_sync_engine=lambda: engine,
        repom_config=SimpleNamespace(
            db_url="sqlite:///C:/tmp/data/repom/fast_domain_dev.sqlite3",
            sqlite=SimpleNamespace(db_file_path="C:/tmp/data/repom/fast_domain_dev.sqlite3"),
        ),
    )

    monkeypatch.setattr(asset_runtime_check, "_get_bootstrap_context", lambda: bootstrap)
    monkeypatch.setattr(asset_runtime_check, "_import_bootstrap_models", lambda: calls.append("import_models"))
    monkeypatch.setattr(
        asset_runtime_check,
        "_ensure_runtime_hook_env",
        lambda: "fast_domain.config_hook:hook_config_runtime_check",
    )

    exit_code = asset_runtime_check.run_bootstrap()
    out = capsys.readouterr().out

    assert exit_code == 0
    assert calls == ["import_models", engine, "dispose"]
    assert "[Bootstrap]" in out
    assert "status              : completed" in out


def test_main_reports_db_bootstrap_hint(monkeypatch, capsys) -> None:
    from fast_domain.assets.manual_tests import asset_runtime_check

    parser = asset_runtime_check.build_parser()
    args = parser.parse_args(["list"])

    monkeypatch.setattr(asset_runtime_check, "build_parser", lambda: parser)
    monkeypatch.setattr(asset_runtime_check.argparse.ArgumentParser, "parse_args", lambda _self: args)
    monkeypatch.setattr(
        asset_runtime_check,
        "print_assets",
        lambda **_kwargs: (_ for _ in ()).throw(
            OperationalError("select 1", {}, Exception("no such table"))
        ),
    )

    exit_code = asset_runtime_check.main()
    err = capsys.readouterr().err

    assert exit_code == 1
    assert "asset-runtime-check bootstrap" in err
