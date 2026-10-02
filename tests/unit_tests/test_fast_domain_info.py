"""Unit tests for fast-domain info CLI.

Testing Guide: docs/guides/testing/README.md
- Mock-based fast unit tests
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from fast_domain.info.models import (
    AppInfo,
    AssetInfo,
    DatabaseInfo,
    FileDescriptorInfo,
    RuntimeInfo,
    RuntimeToolInfo,
    YoutubeDownloadInfo,
)


@pytest.fixture(autouse=True)
def clear_info_service_caches():
    from fast_domain.info.cache import reset_info_caches

    reset_info_caches()
    yield
    reset_info_caches()


def _snapshot_arq_config():
    """Arq 設定値のスナップショット。

    Redis 接続値 (host / port / database) は :mod:`repom.config.config.redis`
    側に一本化されたため (issue #134) ここでは保存しない。
    """
    from fast_domain.config import config

    return {
        "enable": config.arq.enable,
        "redis_docker_start_timeout": config.arq.redis_docker_start_timeout,
    }


def _restore_arq_config(snapshot):
    from fast_domain.config import config

    config.arq.enable = snapshot["enable"]
    config.arq.redis_docker_start_timeout = snapshot["redis_docker_start_timeout"]


def _snapshot_youtube_download_config():
    from fast_domain.config import config

    return {
        "youtube_download_enabled": config.assets.youtube_download_enabled,
        "youtube_download_ytdlp_binary": config.assets.youtube_download_ytdlp_binary,
        "youtube_download_js_runtime": config.assets.youtube_download_js_runtime,
        "youtube_download_ffmpeg_binary": config.assets.youtube_download_ffmpeg_binary,
        "youtube_download_ffprobe_binary": config.assets.youtube_download_ffprobe_binary,
    }


def _restore_youtube_download_config(snapshot):
    from fast_domain.config import config

    config.assets.youtube_download_enabled = snapshot["youtube_download_enabled"]
    config.assets.youtube_download_ytdlp_binary = snapshot[
        "youtube_download_ytdlp_binary"
    ]
    config.assets.youtube_download_js_runtime = snapshot["youtube_download_js_runtime"]
    config.assets.youtube_download_ffmpeg_binary = snapshot[
        "youtube_download_ffmpeg_binary"
    ]
    config.assets.youtube_download_ffprobe_binary = snapshot[
        "youtube_download_ffprobe_binary"
    ]


def _sample_runtime_info() -> RuntimeInfo:
    return RuntimeInfo(
        response_cache_refresh_at="2026-04-11T01:00:00+00:00",
        app=AppInfo(
            root_path="/test/root",
            data_path="/test/data",
            tasks_enabled=True,
            assets_enabled=True,
            auth_enabled=True,
            arq_enabled=True,
            task_log_count=12,
        ),
        database=DatabaseInfo(
            backend="sqlite",
            target="/test/data/db.sqlite3",
            size_bytes=4096,
            size_text="4.00 KB",
            status="ok",
        ),
        assets=AssetInfo(
            enabled=True,
            upload_root="/test/data/uploads/assets",
            filesystem_size_bytes=3072,
            filesystem_size_text="3.00 KB",
            filesystem_file_count=2,
            filesystem_cache_refresh_at="2026-04-11T03:00:00+00:00",
            youtube_download=YoutubeDownloadInfo(
                enabled=True,
                status="ok",
                tools=[
                    RuntimeToolInfo(
                        name="yt-dlp",
                        configured_binary="yt-dlp",
                        resolved_path="/usr/bin/yt-dlp",
                        available=True,
                        status="ok",
                        version="2026.04.29",
                        normalized_version="2026.04.29",
                        version_age_days=100,
                    ),
                ],
            ),
            status="ok",
        ),
    )


def _sample_fd_info() -> FileDescriptorInfo:
    return FileDescriptorInfo(
        pid=123,
        open_fd_count=42,
        open_handle_count=None,
        fd_limit_soft=1024,
        fd_limit_hard=4096,
        fd_usage_ratio=0.041,
        connection_count=3,
        connections_by_status={"ESTABLISHED": 2, "LISTEN": 1},
        connections_by_protocol={"tcp4": 3},
        connections_by_local_port={"8110": 3},
        status="ok",
    )


def test_display_info_with_arq_enabled(monkeypatch, capsys):
    from fast_domain.config import config
    from fast_domain.info import cli

    snapshot = _snapshot_arq_config()
    try:
        config.arq.enable = True
        config.arq.redis_docker_start_timeout = 10

        monkeypatch.setattr(cli, "collect_runtime_info_sync", _sample_runtime_info)
        monkeypatch.setattr(cli, "collect_file_descriptor_info", _sample_fd_info)
        monkeypatch.setattr(cli, "test_redis_connection", lambda: "Connected")

        cli.display_info()
        out = capsys.readouterr().out

        assert "fast-domain Runtime Information" in out
        assert "[Database]" in out
        assert "Backend           : sqlite" in out
        assert "[Assets]" in out
        assert "Filesystem Size   : 3.00 KB" in out
        assert "[YouTube Downloads]" in out
        assert "Enable            : True" in out
        assert "yt-dlp" in out
        assert "2026.04.29" in out
        assert "yt-dlp is 100 days old; update it before YouTube downloads" in out
        assert "Logical Total" not in out
        assert "Task Log Count    : 12" in out
        assert "[Arq Configuration]" in out
        assert "Docker Start Wait : 10" in out
        assert "Redis Status      : Connected" in out
        assert "[File Descriptors]" in out
        assert "Open FDs          : 42" in out
        assert "By Status         : {'ESTABLISHED': 2, 'LISTEN': 1}" in out
    finally:
        _restore_arq_config(snapshot)


def test_display_info_with_arq_disabled(monkeypatch, capsys):
    from fast_domain.config import config
    from fast_domain.info import cli

    snapshot = _snapshot_arq_config()
    try:
        config.arq.enable = False
        runtime_info = _sample_runtime_info()
        runtime_info.app.arq_enabled = False

        monkeypatch.setattr(cli, "collect_runtime_info_sync", lambda: runtime_info)
        monkeypatch.setattr(cli, "collect_file_descriptor_info", _sample_fd_info)
        monkeypatch.setattr(cli, "test_redis_connection", lambda: "Not enabled")

        cli.display_info()
        out = capsys.readouterr().out

        assert "[Arq Configuration]" in out
        assert "Enable            : False" in out
        assert "Redis Status      : Not enabled" in out
    finally:
        _restore_arq_config(snapshot)


def test_display_info_as_json(monkeypatch, capsys):
    from fast_domain.info import cli

    monkeypatch.setattr(cli, "collect_runtime_info_sync", _sample_runtime_info)

    cli.display_info(json_output=True)

    output = json.loads(capsys.readouterr().out)
    assert output["assets"]["youtube_download"]["tools"][0]["in_project_env"] is False
    assert output["assets"]["youtube_download"]["tools"][0]["normalized_version"] == "2026.04.29"


def test_collect_youtube_download_info_reports_disabled_and_missing_tools(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools, service

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = False
        config.assets.youtube_download_ytdlp_binary = "missing-yt-dlp"
        config.assets.youtube_download_ffmpeg_binary = "missing-ffmpeg"
        config.assets.youtube_download_ffprobe_binary = "missing-ffprobe"

        monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: None)
        monkeypatch.setattr(
            runtime_tools,
            "version",
            lambda _name: (_ for _ in ()).throw(runtime_tools.PackageNotFoundError),
        )

        info = service.collect_youtube_download_info()

        assert info.enabled is False
        assert info.status == "disabled"
        assert [tool.name for tool in info.tools] == [
            "yt-dlp",
            "node",
            "ffmpeg",
            "ffprobe",
            "yt-dlp-ejs",
        ]
        assert all(tool.available is False for tool in info.tools)
        assert all(tool.status == "missing" for tool in info.tools)
    finally:
        _restore_youtube_download_config(snapshot)


def test_collect_youtube_download_info_reports_ok_when_tools_run(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools, service

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = True
        config.assets.youtube_download_ytdlp_binary = "yt-dlp"
        config.assets.youtube_download_js_runtime = "node"
        config.assets.youtube_download_ffmpeg_binary = "ffmpeg"
        config.assets.youtube_download_ffprobe_binary = "ffprobe"

        def fake_which(binary: str) -> str:
            return f"/usr/bin/{binary}"

        commands = []

        def fake_run(command, **_kwargs):
            commands.append(command)
            if command[0].endswith("yt-dlp"):
                stdout = "2020.01.01"
            elif command[0].endswith("node"):
                stdout = "v26.5.0"
            elif command[0].endswith("ffmpeg"):
                stdout = "ffmpeg version 6.1.1-3ubuntu5"
            else:
                stdout = "ffprobe version 6.1.1-3ubuntu5"
            return SimpleNamespace(
                returncode=0,
                stdout=f"{stdout}\nsecond line",
                stderr="",
            )

        monkeypatch.setattr(runtime_tools.shutil, "which", fake_which)
        monkeypatch.setattr(runtime_tools.subprocess, "run", fake_run)
        monkeypatch.setattr(runtime_tools, "version", lambda name: "2026.07.04")

        info = service.collect_youtube_download_info()

        assert info.enabled is True
        assert info.status == "ok"
        assert all(tool.available is True for tool in info.tools)
        assert info.tools[0].resolved_path == "/usr/bin/yt-dlp"
        assert info.tools[0].in_project_env is False
        assert info.tools[0].version == "2020.01.01"
        assert info.tools[0].normalized_version == "2020.01.01"
        assert info.tools[0].version_age_days is not None
        assert info.tools[0].version_age_days > service.YT_DLP_STALE_VERSION_DAYS
        assert [tool.status for tool in info.tools] == ["ok", "ok", "ok", "ok", "ok"]
        assert [tool.minimum_version for tool in info.tools] == [
            None,
            "22.0.0",
            "6.1.1",
            "6.1.1",
            None,
        ]
        assert commands == [
            ["/usr/bin/yt-dlp", "--version"],
            ["/usr/bin/node", "--version"],
            ["/usr/bin/ffmpeg", "-version"],
            ["/usr/bin/ffprobe", "-version"],
        ]
    finally:
        _restore_youtube_download_config(snapshot)


def test_collect_youtube_download_info_reports_missing_ejs_solver(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools, service

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = True

        monkeypatch.setattr(
            runtime_tools.shutil, "which", lambda binary: f"/usr/bin/{binary}"
        )
        monkeypatch.setattr(
            runtime_tools.subprocess,
            "run",
            lambda command, **_kwargs: SimpleNamespace(
                returncode=0,
                stdout=(
                    "2026.07.04"
                    if command[0].endswith("yt-dlp")
                    else "v26.5.0"
                    if command[0].endswith("node")
                    else f"{command[0].rsplit('/', 1)[-1]} version 8.1"
                ),
                stderr="",
            ),
        )
        monkeypatch.setattr(
            runtime_tools,
            "version",
            lambda _name: (_ for _ in ()).throw(runtime_tools.PackageNotFoundError),
        )

        info = service.collect_youtube_download_info()

        assert info.status == "unavailable"
        assert info.tools[-1].name == "yt-dlp-ejs"
        assert info.tools[-1].status == "missing"
        assert info.tools[-1].error == "Python package not installed: yt-dlp-ejs"
    finally:
        _restore_youtube_download_config(snapshot)


def test_collect_youtube_download_info_resolves_explicit_node_path(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools, service

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = True
        config.assets.youtube_download_js_runtime = "node:/opt/node/bin/node"
        resolved_binaries = []

        def fake_which(binary: str) -> str:
            resolved_binaries.append(binary)
            return binary

        monkeypatch.setattr(runtime_tools.shutil, "which", fake_which)
        monkeypatch.setattr(
            runtime_tools.subprocess,
            "run",
            lambda command, **_kwargs: SimpleNamespace(
                returncode=0,
                stdout=(
                    "2026.07.04"
                    if command[0].endswith("yt-dlp")
                    else "v26.5.0"
                    if command[0] == "/opt/node/bin/node"
                    else f"{command[0].rsplit('/', 1)[-1]} version 8.1"
                ),
                stderr="",
            ),
        )
        monkeypatch.setattr(runtime_tools, "version", lambda _name: "2026.07.04")

        info = service.collect_youtube_download_info()

        assert info.status == "ok"
        assert info.tools[1].configured_binary == "node:/opt/node/bin/node"
        assert info.tools[1].resolved_path == "/opt/node/bin/node"
        assert resolved_binaries[1] == "/opt/node/bin/node"
    finally:
        _restore_youtube_download_config(snapshot)


def test_collect_youtube_download_info_reuses_cached_result(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools, service

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = True
        probe_calls = 0

        def fake_probe(**kwargs):
            nonlocal probe_calls
            probe_calls += 1
            return RuntimeToolInfo(
                name=kwargs["name"],
                configured_binary=kwargs["configured_binary"],
                resolved_path="/usr/bin/tool",
                available=True,
                status="ok",
            )

        monkeypatch.setattr(runtime_tools, "_collect_runtime_tool_info", fake_probe)
        monkeypatch.setattr(runtime_tools, "version", lambda _name: "2026.07.04")

        first = service.collect_youtube_download_info()
        second = service.collect_youtube_download_info()

        assert first is second
        assert probe_calls == 4
    finally:
        _restore_youtube_download_config(snapshot)


def test_collect_asset_info_sync_bypasses_youtube_download_info_cache(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import collectors, runtime_tools

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = True
        probe_calls = 0

        def fake_probe(**kwargs):
            nonlocal probe_calls
            probe_calls += 1
            return RuntimeToolInfo(
                name=kwargs["name"],
                configured_binary=kwargs["configured_binary"],
                resolved_path="/usr/bin/tool",
                available=True,
                status="ok",
            )

        monkeypatch.setattr(runtime_tools, "_collect_runtime_tool_info", fake_probe)
        monkeypatch.setattr(runtime_tools, "version", lambda _name: "2026.07.04")
        monkeypatch.setattr(
            collectors, "_collect_directory_stats", lambda _path_str: (0, 0)
        )

        collectors.collect_asset_info_sync()
        collectors.collect_asset_info_sync()

        assert probe_calls == 8
    finally:
        _restore_youtube_download_config(snapshot)


@pytest.mark.asyncio
async def test_collect_youtube_download_info_async_reports_missing_ejs_solver(monkeypatch):
    from fast_domain.config import config
    from fast_domain.info import runtime_tools

    snapshot = _snapshot_youtube_download_config()
    try:
        config.assets.youtube_download_enabled = True
        monkeypatch.setattr(
            runtime_tools,
            "_collect_runtime_tool_info",
            lambda **kwargs: RuntimeToolInfo(
                name=kwargs["name"],
                configured_binary=kwargs["configured_binary"],
                resolved_path="/usr/bin/tool",
                available=True,
                status="ok",
            ),
        )
        monkeypatch.setattr(
            runtime_tools,
            "version",
            lambda _name: (_ for _ in ()).throw(runtime_tools.PackageNotFoundError),
        )

        info = await runtime_tools.collect_youtube_download_info_async()

        assert info.status == "unavailable"
        assert info.tools[-1].name == "yt-dlp-ejs"
        assert info.tools[-1].status == "missing"
    finally:
        _restore_youtube_download_config(snapshot)


def test_collect_runtime_tool_info_reports_project_environment(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(
        runtime_tools.shutil,
        "which",
        lambda _binary: "C:/project/.venv/Scripts/tool.exe",
    )
    monkeypatch.setattr(runtime_tools.sys, "prefix", "C:/project/.venv")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="1.0", stderr=""),
    )

    info = runtime_tools._collect_runtime_tool_info(name="tool", configured_binary="tool")

    assert info.in_project_env is True


def test_collect_runtime_tool_info_reports_version_below_supported_floor(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout="ffmpeg version 5.1.6",
            stderr="",
        ),
    )

    info = runtime_tools._collect_runtime_tool_info(
        name="ffmpeg",
        configured_binary="ffmpeg",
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
def test_collect_runtime_tool_info_enforces_declared_ffmpeg_floor(
    monkeypatch, output, expected_status
):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=output,
            stderr="",
        ),
    )

    info = runtime_tools._collect_runtime_tool_info(
        name="ffmpeg",
        configured_binary="ffmpeg",
        minimum_version=runtime_tools.FFMPEG_MINIMUM_VERSION,
    )

    assert runtime_tools.FFMPEG_MINIMUM_VERSION == (6, 1, 1)
    assert info.status == expected_status
    assert info.minimum_version == "6.1.1"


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
    from fast_domain.info import runtime_tools

    assert runtime_tools._version_from_output(output, name="ffmpeg") == expected


def test_collect_runtime_tool_info_reports_unknown_version(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout="ffmpeg version N-113306-g1f2e3d4",
            stderr="",
        ),
    )

    info = runtime_tools._collect_runtime_tool_info(
        name="ffmpeg",
        configured_binary="ffmpeg",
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
def test_collect_runtime_tool_info_normalizes_supported_versions(
    monkeypatch, output, expected
):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/tool")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=output,
            stderr="",
        ),
    )

    name = output.split()[0]
    info = runtime_tools._collect_runtime_tool_info(name=name, configured_binary=name)

    assert info.version == output
    assert info.normalized_version == expected


def test_collect_runtime_tool_info_preserves_zero_padded_ytdlp_version(monkeypatch):
    from fast_domain.info import runtime_tools

    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/yt-dlp")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout="2026.07.04",
            stderr="",
        ),
    )

    info = runtime_tools._collect_runtime_tool_info(
        name="yt-dlp", configured_binary="yt-dlp"
    )

    assert info.version == "2026.07.04"
    assert info.normalized_version == "2026.07.04"


def test_collect_runtime_tool_info_normalizes_anchored_ytdlp_version(monkeypatch):
    from fast_domain.info import runtime_tools

    output = "yt-dlp version 2026.07.04"
    monkeypatch.setattr(runtime_tools.shutil, "which", lambda _binary: "/usr/bin/yt-dlp")
    monkeypatch.setattr(
        runtime_tools.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=output,
            stderr="",
        ),
    )

    info = runtime_tools._collect_runtime_tool_info(
        name="yt-dlp", configured_binary="yt-dlp"
    )

    assert info.version == output
    assert info.normalized_version == "2026.07.04"


def test_collect_file_descriptor_info_counts_connections(monkeypatch):
    from fast_domain.info import file_descriptors, service

    class FakeProcess:
        pid = 4321

        def num_fds(self):
            return 100

        def rlimit(self, _resource):
            return 1024, 4096

        def net_connections(self, *, kind: str):
            assert kind == "inet"
            return [
                SimpleNamespace(
                    family=socket.AF_INET,
                    type=socket.SOCK_STREAM,
                    status="ESTABLISHED",
                    laddr=("127.0.0.1", 8110),
                ),
                SimpleNamespace(
                    family=socket.AF_INET,
                    type=socket.SOCK_STREAM,
                    status="ESTABLISHED",
                    laddr=("127.0.0.1", 8110),
                ),
                SimpleNamespace(
                    family=socket.AF_INET6,
                    type=socket.SOCK_STREAM,
                    status="LISTEN",
                    laddr=("::", 8110),
                ),
            ]

    monkeypatch.setattr(file_descriptors.psutil, "Process", lambda: FakeProcess())
    monkeypatch.setattr(file_descriptors.psutil, "RLIMIT_NOFILE", object(), raising=False)

    info = service.collect_file_descriptor_info()

    assert info.pid == 4321
    assert info.open_fd_count == 100
    assert info.fd_limit_soft == 1024
    assert info.fd_usage_ratio == 0.0977
    assert info.connection_count == 3
    assert info.connections_by_status == {"ESTABLISHED": 2, "LISTEN": 1}
    assert info.connections_by_protocol == {"tcp4": 2, "tcp6": 1}
    assert info.connections_by_local_port == {"8110": 3}


@pytest.mark.asyncio
async def test_collect_database_info_async_unsupported_backend_uses_db_url(monkeypatch):
    from fast_domain.info.service import _collect_database_info_async

    fake_config = SimpleNamespace(
        db_type="unsupported-backend",
        db_url="unsupported://db.example.local/test",
    )
    monkeypatch.setattr("repom.config.config", fake_config)

    info = await _collect_database_info_async(session=None)

    assert info.backend == "unsupported-backend"
    assert info.target == "unsupported://db.example.local/test"
    assert info.status == "unsupported"
    assert "Unsupported database backend" in info.error


@pytest.mark.asyncio
async def test_collect_database_info_async_postgres_skips_size_query_by_default(
    monkeypatch,
):
    from fast_domain.info.service import _collect_database_info_async

    fake_config = SimpleNamespace(
        db_type="postgres",
        db_name="app_db",
        postgres_db="",
        db_url="postgresql+psycopg://user:pass@localhost:5432/app_db",
    )
    mock_session = Mock()

    monkeypatch.setattr("repom.config.config", fake_config)

    info = await _collect_database_info_async(
        session=mock_session,
        include_database_size=False,
    )

    mock_session.execute.assert_not_called()
    assert info.backend == "postgres"
    assert info.target == "app_db"
    assert info.size_bytes is None
    assert info.size_text == "N/A (skipped)"
    assert info.status == "ok"


@pytest.mark.asyncio
async def test_collect_task_log_count_async_uses_12h_cache(monkeypatch):
    from fast_domain.info import service

    first_result = Mock()
    first_result.scalar_one.return_value = 7

    session = AsyncMock()
    session.execute.return_value = first_result

    first = await service._collect_task_log_count_async(session)
    second = await service._collect_task_log_count_async(session)

    assert first == 7
    assert second == 7
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_collect_task_log_count_async_refreshes_after_cache_expiry():
    from fast_domain.info import cache, service

    second_result = Mock()
    second_result.scalar_one.return_value = 9

    session = AsyncMock()
    session.execute.return_value = second_result

    expired_now = (
        service.time.monotonic() - cache.TASK_LOG_COUNT_CACHE_TTL_SECONDS - 1.0
    )
    cache.task_log_count_cache = (expired_now, 7)

    refreshed = await service._collect_task_log_count_async(session)

    assert refreshed == 9
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tasks_enabled", "query_raises", "expected_count"),
    [
        (False, False, None),
        (True, False, 7),
        (True, True, None),
    ],
)
async def test_collect_runtime_info_async_task_log_count_respects_tasks_setting(
    monkeypatch,
    caplog,
    tasks_enabled,
    query_raises,
    expected_count,
):
    from fast_domain.info import service

    result = Mock()
    result.scalar_one.return_value = 7
    session = AsyncMock()
    if query_raises:
        session.execute.side_effect = RuntimeError("database unavailable")
    else:
        session.execute.return_value = result

    async def fake_database_info(_: object, *, include_database_size: bool = False):
        return DatabaseInfo(
            backend="sqlite",
            target="db.sqlite3",
            size_bytes=None,
            size_text="N/A",
            status="ok",
        )

    async def fake_asset_info(_: object, *, include_assets_fs: bool):
        return (
            AssetInfo(
                enabled=False,
                upload_root="/tmp/assets",
                filesystem_size_bytes=0,
                filesystem_size_text="0 B",
                filesystem_file_count=0,
                status="disabled",
            ),
            0.0,
            0.0,
        )

    monkeypatch.setattr(service.fast_domain_config.tasks, "enable", tasks_enabled)
    monkeypatch.setattr(service, "_collect_database_info_async", fake_database_info)
    monkeypatch.setattr(
        service, "_collect_asset_info_with_phase_async", fake_asset_info
    )

    with caplog.at_level(logging.WARNING):
        info = await service.collect_runtime_info(session=session)

    warnings = [record.getMessage() for record in caplog.records]
    assert info.app.task_log_count == expected_count
    assert session.execute.await_count == int(tasks_enabled)
    if query_raises:
        assert warnings == ["Failed to collect task log count: database unavailable"]
    else:
        assert warnings == []


@pytest.mark.parametrize(
    ("tasks_enabled", "query_raises", "expected_count"),
    [
        (False, False, None),
        (True, False, 7),
        (True, True, None),
    ],
)
def test_collect_runtime_info_sync_task_log_count_respects_tasks_setting(
    monkeypatch,
    caplog,
    tasks_enabled,
    query_raises,
    expected_count,
):
    from fast_domain.info import service

    session = Mock()
    if query_raises:
        session.query.side_effect = RuntimeError("database unavailable")
    else:
        session.query.return_value.count.return_value = 7
    transaction = MagicMock()
    transaction.__enter__.return_value = session

    monkeypatch.setattr(service.fast_domain_config.tasks, "enable", tasks_enabled)
    monkeypatch.setattr(
        "repom.database.get_reusable_sync_transaction", Mock(return_value=transaction)
    )
    monkeypatch.setattr(
        service,
        "_collect_database_info_sync",
        lambda: DatabaseInfo(
            backend="sqlite",
            target="db.sqlite3",
            size_bytes=None,
            size_text="N/A",
            status="ok",
        ),
    )
    monkeypatch.setattr(service, "_collect_directory_stats", lambda _: (0, 0))
    monkeypatch.setattr(
        service,
        "collect_youtube_download_info",
        lambda: YoutubeDownloadInfo(enabled=False, status="disabled"),
    )

    with caplog.at_level(logging.WARNING):
        info = service.collect_runtime_info_sync()

    warnings = [record.getMessage() for record in caplog.records]
    assert info.app.task_log_count == expected_count
    assert session.query.call_count == int(tasks_enabled)
    if query_raises:
        assert warnings == ["Failed to collect task log count: database unavailable"]
    else:
        assert warnings == []


@pytest.mark.asyncio
async def test_collect_directory_stats_async_returns_refresh_time_and_reuses_cached_value(
    monkeypatch,
):
    from fast_domain.info import cache, collectors, service

    monotonic_now = 1000.0
    wall_clock_now = 1_700_000_000.0
    calls: list[str] = []

    def fake_monotonic():
        return monotonic_now

    def fake_time():
        return wall_clock_now

    def fake_collect(path_str: str):
        calls.append(path_str)
        return 300, 2

    monkeypatch.setattr(service.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(service.time, "time", fake_time)
    monkeypatch.setattr(
        "fast_domain.info.collectors._collect_directory_stats", fake_collect
    )

    (
        first_size,
        first_count,
        first_refresh_at,
        _,
    ) = await collectors._collect_directory_stats_async(
        "/tmp/assets",
        include_assets_fs=True,
    )
    monotonic_now += 60.0
    wall_clock_now += 60.0
    (
        second_size,
        second_count,
        second_refresh_at,
        _,
    ) = await collectors._collect_directory_stats_async(
        "/tmp/assets",
        include_assets_fs=True,
    )

    assert first_size == 300
    assert first_count == 2
    assert (
        first_refresh_at == wall_clock_now - 60.0 + cache.FS_STATS_CACHE_TTL_SECONDS
    )
    assert second_size == 300
    assert second_count == 2
    assert second_refresh_at == first_refresh_at
    assert calls == ["/tmp/assets"]


@pytest.mark.asyncio
async def test_collect_directory_stats_async_skips_scan_when_disabled(monkeypatch):
    from fast_domain.info import collectors

    def _raise_if_called(_: str):
        raise AssertionError("filesystem scan must not run")

    monkeypatch.setattr(collectors, "_collect_directory_stats", _raise_if_called)

    size, count, refresh_at, _ = await collectors._collect_directory_stats_async(
        "/tmp/assets",
        include_assets_fs=False,
    )

    assert size == 0
    assert count == 0
    assert refresh_at is None


@pytest.mark.asyncio
async def test_collect_runtime_info_uses_response_cache_for_same_query(monkeypatch):
    from fast_domain.info import service

    monkeypatch.setattr(service.fast_domain_config.tasks, "enable", True)
    task_calls = 0
    database_calls = 0
    assets_calls = 0

    async def fake_task_log_count(_: object):
        nonlocal task_calls
        task_calls += 1
        return 5

    async def fake_database_info(_: object, *, include_database_size: bool = False):
        nonlocal database_calls
        database_calls += 1
        return DatabaseInfo(
            backend="sqlite",
            target="db.sqlite3",
            size_bytes=None,
            size_text="N/A",
            status="ok",
        )

    async def fake_asset_info(_: object, *, include_assets_fs: bool):
        nonlocal assets_calls
        assets_calls += 1
        return (
            AssetInfo(
                enabled=True,
                upload_root="/tmp/assets",
                filesystem_size_bytes=10,
                filesystem_size_text="10 B",
                filesystem_file_count=1,
                filesystem_cache_refresh_at="2026-04-11T00:00:00+00:00",
                status="ok",
            ),
            0.0,
            0.0,
        )

    monkeypatch.setattr(service, "_collect_task_log_count_async", fake_task_log_count)
    monkeypatch.setattr(service, "_collect_database_info_async", fake_database_info)
    monkeypatch.setattr(
        service, "_collect_asset_info_with_phase_async", fake_asset_info
    )

    first = await service.collect_runtime_info(
        session=None,
        include_assets_fs=True,
        include_database_size=False,
    )
    second = await service.collect_runtime_info(
        session=None,
        include_assets_fs=True,
        include_database_size=False,
    )

    assert first is second
    assert first.response_cache_refresh_at is not None
    assert task_calls == 1
    assert database_calls == 1
    assert assets_calls == 1


@pytest.mark.asyncio
async def test_collect_runtime_info_separates_response_cache_by_query(monkeypatch):
    from fast_domain.info import service

    database_flags: list[bool] = []
    assets_flags: list[bool] = []

    async def fake_task_log_count(_: object):
        return 5

    async def fake_database_info(_: object, *, include_database_size: bool = False):
        database_flags.append(include_database_size)
        return DatabaseInfo(
            backend="sqlite",
            target="db.sqlite3",
            size_bytes=None,
            size_text="N/A",
            status="ok",
        )

    async def fake_asset_info(_: object, *, include_assets_fs: bool):
        assets_flags.append(include_assets_fs)
        return (
            AssetInfo(
                enabled=True,
                upload_root="/tmp/assets",
                filesystem_size_bytes=10,
                filesystem_size_text="10 B",
                filesystem_file_count=1,
                filesystem_cache_refresh_at=None,
                status="ok",
            ),
            0.0,
            0.0,
        )

    monkeypatch.setattr(service, "_collect_task_log_count_async", fake_task_log_count)
    monkeypatch.setattr(service, "_collect_database_info_async", fake_database_info)
    monkeypatch.setattr(
        service, "_collect_asset_info_with_phase_async", fake_asset_info
    )

    await service.collect_runtime_info(
        session=None,
        include_assets_fs=True,
        include_database_size=False,
    )
    await service.collect_runtime_info(
        session=None,
        include_assets_fs=False,
        include_database_size=False,
    )
    await service.collect_runtime_info(
        session=None,
        include_assets_fs=True,
        include_database_size=True,
    )

    assert assets_flags == [True, False, True]
    assert database_flags == [False, False, True]


@pytest.mark.asyncio
async def test_collect_runtime_info_refreshes_response_cache_after_ttl(monkeypatch):
    from fast_domain.info import cache, service

    monkeypatch.setattr(service.fast_domain_config.tasks, "enable", True)
    monotonic_now = 1000.0
    wall_clock_now = 1_700_000_000.0
    task_calls = 0

    def fake_monotonic():
        return monotonic_now

    def fake_time():
        return wall_clock_now

    async def fake_task_log_count(_: object):
        nonlocal task_calls
        task_calls += 1
        return task_calls

    async def fake_database_info(_: object, *, include_database_size: bool = False):
        return DatabaseInfo(
            backend="sqlite",
            target="db.sqlite3",
            size_bytes=None,
            size_text="N/A",
            status="ok",
        )

    async def fake_asset_info(_: object, *, include_assets_fs: bool):
        return (
            AssetInfo(
                enabled=True,
                upload_root="/tmp/assets",
                filesystem_size_bytes=10,
                filesystem_size_text="10 B",
                filesystem_file_count=1,
                filesystem_cache_refresh_at=None,
                status="ok",
            ),
            0.0,
            0.0,
        )

    monkeypatch.setattr(service.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(service.time, "time", fake_time)
    monkeypatch.setattr(service, "_collect_task_log_count_async", fake_task_log_count)
    monkeypatch.setattr(service, "_collect_database_info_async", fake_database_info)
    monkeypatch.setattr(
        service, "_collect_asset_info_with_phase_async", fake_asset_info
    )

    first = await service.collect_runtime_info(
        session=None,
        include_assets_fs=True,
        include_database_size=False,
    )
    monotonic_now += cache.RUNTIME_INFO_CACHE_TTL_SECONDS + 1.0
    wall_clock_now += cache.RUNTIME_INFO_CACHE_TTL_SECONDS + 1.0
    second = await service.collect_runtime_info(
        session=None,
        include_assets_fs=True,
        include_database_size=False,
    )

    assert first is not second
    assert first.response_cache_refresh_at != second.response_cache_refresh_at
    assert first.app.task_log_count == 1
    assert second.app.task_log_count == 2


@pytest.mark.asyncio
async def test_youtube_tool_probes_do_not_block_event_loop(monkeypatch):
    from fast_domain.info import runtime_tools

    event_loop_thread = threading.get_ident()
    probe_threads = []

    def delayed_probe(**kwargs):
        probe_threads.append(threading.get_ident())
        time.sleep(0.05)
        return RuntimeToolInfo(
            name=kwargs["name"],
            configured_binary=kwargs["configured_binary"],
            resolved_path=None,
            available=False,
            status="missing",
        )

    monkeypatch.setattr(runtime_tools, "_collect_runtime_tool_info", delayed_probe)

    heartbeat = False

    async def tick():
        nonlocal heartbeat
        await asyncio.sleep(0.01)
        heartbeat = True

    await asyncio.gather(runtime_tools.collect_youtube_download_info_async(), tick())

    assert heartbeat is True
    assert probe_threads
    assert all(thread_id != event_loop_thread for thread_id in probe_threads)


@pytest.mark.asyncio
async def test_youtube_tool_probes_run_concurrently(monkeypatch):
    from fast_domain.info import runtime_tools

    probe_barrier = threading.Barrier(2)
    concurrent_probes = 0
    concurrent_probes_lock = threading.Lock()

    def delayed_probe(**kwargs):
        nonlocal concurrent_probes
        try:
            probe_barrier.wait(timeout=1)
        except threading.BrokenBarrierError:
            pass
        else:
            with concurrent_probes_lock:
                concurrent_probes += 1
        return RuntimeToolInfo(
            name=kwargs["name"],
            configured_binary=kwargs["configured_binary"],
            resolved_path=None,
            available=False,
            status="missing",
        )

    monkeypatch.setattr(runtime_tools, "_collect_runtime_tool_info", delayed_probe)

    await runtime_tools.collect_youtube_download_info_async()

    assert concurrent_probes >= 2


@pytest.mark.asyncio
async def test_collect_runtime_info_uses_single_flight_refresh(monkeypatch):
    from fast_domain.info import service

    refresh_calls = 0

    async def delayed_refresh(*_args, **_kwargs):
        nonlocal refresh_calls
        refresh_calls += 1
        await asyncio.sleep(0.02)
        return _sample_runtime_info()

    monkeypatch.setattr(service, "_refresh_runtime_info", delayed_refresh)

    first, second = await asyncio.gather(
        service.collect_runtime_info(include_assets_fs=True),
        service.collect_runtime_info(include_assets_fs=True),
    )

    assert refresh_calls == 1
    assert first is second


@pytest.mark.asyncio
async def test_file_descriptor_route_uses_thread_for_process_inspection(monkeypatch):
    from fast_domain.info.api import routes

    event_loop_thread = threading.get_ident()
    collection_threads = []

    def delayed_collection():
        collection_threads.append(threading.get_ident())
        time.sleep(0.05)
        return _sample_fd_info()

    monkeypatch.setattr(routes, "collect_file_descriptor_info", delayed_collection)

    heartbeat = False

    async def tick():
        nonlocal heartbeat
        await asyncio.sleep(0.01)
        heartbeat = True

    info, _ = await asyncio.gather(routes.get_file_descriptor_info(), tick())

    assert heartbeat is True
    assert collection_threads
    assert all(thread_id != event_loop_thread for thread_id in collection_threads)
    assert info["pid"] == 123
