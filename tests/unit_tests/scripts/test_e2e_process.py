from __future__ import annotations

from types import SimpleNamespace

import pytest

from fast_domain.scripts import _e2e_process
from tests.fixtures.e2e import make_run_config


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

    _e2e_process.start_worker(make_run_config("youtube"))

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


@pytest.mark.parametrize(
    ("pid", "label"),
    [
        pytest.param(456, "arq worker", id="worker"),
        pytest.param(123, "server", id="server"),
    ],
)
def test_stop_process_tree_kills_on_windows(monkeypatch, pid, label) -> None:
    calls = []

    class Process:
        pass

    process = Process()
    process.pid = pid

    def poll():
        return 0 if calls else None

    def wait(timeout):
        calls.append(("wait", timeout))

    process.poll = poll
    process.wait = wait

    monkeypatch.setattr(_e2e_process.os, "name", "nt")
    monkeypatch.setattr(
        _e2e_process.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(("run", command)),
    )

    _e2e_process.stop_process(
        SimpleNamespace(
            process=process, log_file=SimpleNamespace(close=lambda: None), label=label
        )
    )

    assert calls[0] == ("run", ["taskkill", "/PID", str(pid), "/T", "/F"])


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

    _e2e_process.start_server(make_run_config("video"))

    assert captured["env"]["FAST_DOMAIN_DISABLE_RELOAD"] == "1"
    assert captured["env"]["FAST_DOMAIN_SERVER_PORT"] == "8111"


def test_wait_for_port_release_returns_false_when_port_remains_listening(monkeypatch) -> None:
    monkeypatch.setattr(_e2e_process, "DEFAULT_PORT_RELEASE_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(_e2e_process, "_is_port_listening", lambda _host, _port: True)

    assert not _e2e_process.wait_for_port_release("http://localhost:8111")
