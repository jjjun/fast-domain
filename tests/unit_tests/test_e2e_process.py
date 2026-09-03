from __future__ import annotations

from types import SimpleNamespace

import pytest

from fast_domain.scripts import _e2e_process
from fast_domain.scripts.run_e2e import RunConfig


def _config(
    target: str,
    *,
    script_args: list[str] | None = None,
) -> RunConfig:
    return RunConfig(
        target=target,
        base_url="http://localhost:8111",
        admin_email="admin@localhost",
        admin_password="admin123",
        no_server=True,
        keep_server_on_failure=False,
        server_timeout_seconds=1.0,
        script_args=script_args or [],
    )


def test_start_worker_uses_configured_worker_module(monkeypatch, tmp_path) -> None:
    captured = {}

    class FakeLogFile:
        name = str(tmp_path / "worker.log")

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace()

    monkeypatch.setattr(
        _e2e_process.tempfile,
        "NamedTemporaryFile",
        lambda **_kwargs: FakeLogFile(),
    )
    monkeypatch.setattr(_e2e_process.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        _e2e_process.fast_domain_config.arq,
        "worker_module",
        "fast_domain.arq.worker.WorkerSettings",
    )

    _e2e_process.start_worker(_config("youtube"))

    assert captured["command"] == [
        _e2e_process.sys.executable,
        "-m",
        "arq",
        "fast_domain.arq.worker.WorkerSettings",
    ]
    assert captured["env"]["FAST_DOMAIN_ARQ_CRON_ENABLED"] == "0"
    assert captured["env"]["FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS"] == str(
        _e2e_process.WORKER_POLL_DELAY_SECONDS
    )


def test_wait_for_worker_startup_raises_on_early_exit(tmp_path) -> None:
    log_path = tmp_path / "worker.log"
    log_path.write_text("boom", encoding="utf-8")

    class Process:
        returncode = 1

        def poll(self):
            return 1

    with pytest.raises(_e2e_process.OrchestrationFailure, match="arq worker process exited early"):
        _e2e_process.wait_for_worker_startup(Process(), log_path=log_path, grace_seconds=1.0)


def test_stop_process_tree_kills_on_windows_for_worker(monkeypatch) -> None:
    calls = []

    class Process:
        pid = 456

        def poll(self):
            return 0 if calls else None

        def wait(self, timeout):
            calls.append(("wait", timeout))

    monkeypatch.setattr(_e2e_process.os, "name", "nt")
    monkeypatch.setattr(
        _e2e_process.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(("run", command)),
    )

    _e2e_process.stop_process(
        SimpleNamespace(
            process=Process(), log_file=SimpleNamespace(close=lambda: None), label="arq worker"
        )
    )

    assert calls[0] == ("run", ["taskkill", "/PID", "456", "/T", "/F"])


def test_start_server_disables_reload_and_uses_base_url_port(monkeypatch, tmp_path) -> None:
    captured = {}

    class FakeLogFile:
        name = str(tmp_path / "server.log")

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace()

    monkeypatch.setattr(
        _e2e_process.tempfile,
        "NamedTemporaryFile",
        lambda **_kwargs: FakeLogFile(),
    )
    monkeypatch.setattr(_e2e_process.subprocess, "Popen", fake_popen)

    _e2e_process.start_server(_config("video"))

    assert captured["env"]["FAST_DOMAIN_DISABLE_RELOAD"] == "1"
    assert captured["env"]["FAST_DOMAIN_SERVER_PORT"] == "8111"


def test_stop_process_tree_kills_on_windows_for_server(monkeypatch) -> None:
    calls = []

    class Process:
        pid = 123

        def poll(self):
            return 0 if calls else None

        def wait(self, timeout):
            calls.append(("wait", timeout))

    monkeypatch.setattr(_e2e_process.os, "name", "nt")
    monkeypatch.setattr(
        _e2e_process.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(("run", command)),
    )

    _e2e_process.stop_process(
        SimpleNamespace(
            process=Process(), log_file=SimpleNamespace(close=lambda: None), label="server"
        )
    )

    assert calls[0] == ("run", ["taskkill", "/PID", "123", "/T", "/F"])


def test_wait_for_port_release_returns_false_when_port_remains_listening(monkeypatch) -> None:
    monkeypatch.setattr(_e2e_process, "DEFAULT_PORT_RELEASE_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(_e2e_process, "_is_port_listening", lambda _host, _port: True)

    assert not _e2e_process.wait_for_port_release("http://localhost:8111")
