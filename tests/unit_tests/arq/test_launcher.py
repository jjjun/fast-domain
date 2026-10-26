from __future__ import annotations

import io
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from fast_domain.arq import launcher
from fast_domain.config import config


class CompletedProcess:
    def __init__(self, returncode: int, stdout=None) -> None:
        self.returncode = returncode
        self.stdout = stdout

    def poll(self) -> int:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode


def test_run_worker_mirrors_output_and_appends_to_daily_log(
    monkeypatch,
    tmp_path: Path,
    capfd,
):
    captured = {}
    log_dir = tmp_path / "worker-logs"
    log_dir.mkdir()
    log_path = log_dir / f"arq-worker_{date.today():%Y-%m-%d}.log"
    log_path.write_text("existing output\n", encoding="utf-8")

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return CompletedProcess(23, io.StringIO("new output\n"))

    monkeypatch.setattr(config.arq, "worker_module", "configured.worker.Settings")
    monkeypatch.setenv("ARQ_LAUNCHER_TEST", "inherited")
    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    bootstrap = Mock()
    monkeypatch.setattr(launcher, "ensure_redis_running", bootstrap)

    result = launcher.run_worker(log_dir=log_dir)

    assert result == 23
    bootstrap.assert_called_once_with()
    assert captured["command"] == [
        sys.executable,
        "-m",
        "arq",
        "configured.worker.Settings",
    ]
    assert captured["env"]["FAST_DOMAIN_ARQ_CRON_ENABLED"] == "1"
    assert captured["env"]["FAST_DOMAIN_ARQ_WORKER_MODULE"] == "configured.worker.Settings"
    assert captured["env"]["ARQ_LAUNCHER_TEST"] == "inherited"
    assert captured["env"]["PYTHONUNBUFFERED"] == "1"
    assert captured["stdout"] == subprocess.PIPE
    assert captured["stderr"] == subprocess.STDOUT
    assert captured["text"] is True
    assert log_path.read_text(encoding="utf-8") == "existing output\nnew output\n"
    assert capfd.readouterr().out == "new output\n"
    assert "start_new_session" in captured or "creationflags" in captured


def test_run_worker_redacts_sensitive_output_before_mirroring_and_logging(
    monkeypatch,
    tmp_path: Path,
    capfd,
):
    line = "job: api_key=api-secret-value redis://worker:redis-secret-value@redis.example.test/1\n"

    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: CompletedProcess(0, io.StringIO(line)),
    )
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())

    result = launcher.run_worker("valid.worker.Settings", log_dir=tmp_path)

    assert result == 0
    stdout = capfd.readouterr().out
    log_path = tmp_path / f"arq-worker_{date.today():%Y-%m-%d}.log"
    daily_log = log_path.read_text(encoding="utf-8")
    for text in (stdout, daily_log):
        for secret in ("api-secret-value", "redis-secret-value"):
            leaked = secret in text
            assert not leaked
        assert "api_key=[REDACTED]" in text
        assert "worker:[REDACTED]@redis.example.test" in text


def test_run_worker_replaces_line_when_redaction_raises_and_continues(
    monkeypatch,
    tmp_path: Path,
    capfd,
):
    lines = "credential=must-not-be-logged\nsafe output\n"

    def fake_popen(command, **kwargs):
        return CompletedProcess(0, io.StringIO(lines))

    def redact_sensitive_text(line: str) -> str:
        if "credential=" in line:
            raise ValueError("redaction failed")
        return line

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())
    monkeypatch.setattr(launcher, "redact_sensitive_text", redact_sensitive_text)

    result = launcher.run_worker("valid.worker.Settings", log_dir=tmp_path)

    assert result == 0
    stdout = capfd.readouterr().out
    log_path = tmp_path / f"arq-worker_{date.today():%Y-%m-%d}.log"
    daily_log = log_path.read_text(encoding="utf-8")
    assert stdout == "[REDACTION ERROR]\nsafe output\n"
    assert daily_log == "[REDACTION ERROR]\nsafe output\n"
    for text in (stdout, daily_log):
        leaked = "must-not-be-logged" in text
        assert not leaked


def test_run_worker_preserves_crlf_after_redaction_in_daily_log(
    monkeypatch,
    tmp_path: Path,
    capfd,
):
    line = "job: api_key=crlf-secret\r\n"

    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: CompletedProcess(0, io.StringIO(line)),
    )
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())

    result = launcher.run_worker("valid.worker.Settings", log_dir=tmp_path)

    assert result == 0
    stdout = capfd.readouterr().out
    log_path = tmp_path / f"arq-worker_{date.today():%Y-%m-%d}.log"
    daily_log = log_path.read_bytes()
    assert "api_key=[REDACTED]" in stdout
    assert daily_log.endswith(b"\r\n")
    leaked = b"crlf-secret" in daily_log
    assert not leaked


def test_run_worker_override_sets_worker_environment(monkeypatch, tmp_path: Path):
    captured = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return CompletedProcess(0, io.StringIO())

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())

    result = launcher.run_worker(
        "custom.worker.Settings",
        cron_enabled=False,
        log_dir=tmp_path,
    )

    assert result == 0
    assert captured["env"]["FAST_DOMAIN_ARQ_CRON_ENABLED"] == "0"
    assert captured["env"]["FAST_DOMAIN_ARQ_WORKER_MODULE"] == "custom.worker.Settings"


def test_run_worker_defaults_log_dir_under_configured_data_path(monkeypatch, tmp_path: Path):
    captured = {}
    data_path = tmp_path / "data"

    def fake_popen(command, **kwargs):
        captured.update(kwargs)
        return CompletedProcess(0, io.StringIO())

    monkeypatch.setattr(config, "data_path", str(data_path))
    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())

    result = launcher.run_worker("configured.worker.Settings")

    assert result == 0
    assert captured["stdout"] == subprocess.PIPE
    assert (data_path / "logs" / "arq-worker").is_dir()


@pytest.mark.parametrize("module", [None, "", "pkg.worker; echo unsafe", "one"])
def test_run_worker_rejects_invalid_module_before_bootstrap(
    monkeypatch,
    tmp_path: Path,
    module: str | None,
):
    monkeypatch.setattr(config.arq, "worker_module", "invalid module")
    bootstrap = Mock()
    popen = Mock()
    monkeypatch.setattr(launcher, "ensure_redis_running", bootstrap)
    monkeypatch.setattr(launcher.subprocess, "Popen", popen)

    with pytest.raises(ValueError, match="worker_module must be a dotted Python path"):
        launcher.run_worker(module, log_dir=tmp_path)

    bootstrap.assert_not_called()
    popen.assert_not_called()


@pytest.mark.parametrize("timeout", [-1.0, float("nan"), float("inf")])
def test_run_worker_rejects_invalid_drain_timeout(
    monkeypatch,
    tmp_path: Path,
    timeout: float,
):
    bootstrap = Mock()
    monkeypatch.setattr(launcher, "ensure_redis_running", bootstrap)

    with pytest.raises(ValueError, match="drain_timeout must be a finite"):
        launcher.run_worker("valid.worker.Settings", log_dir=tmp_path, drain_timeout=timeout)

    bootstrap.assert_not_called()


@pytest.mark.parametrize("retention", [0, -1, 1.5, True])
def test_run_worker_rejects_invalid_log_retention_days(
    monkeypatch,
    tmp_path: Path,
    retention: int,
):
    bootstrap = Mock()
    monkeypatch.setattr(launcher, "ensure_redis_running", bootstrap)

    with pytest.raises(ValueError, match="log_retention_days must be a positive integer"):
        launcher.run_worker(
            "valid.worker.Settings",
            log_dir=tmp_path,
            log_retention_days=retention,
        )

    bootstrap.assert_not_called()


def test_validate_worker_module():
    assert (
        launcher.validate_worker_module("fast_domain.arq.worker.WorkerSettings")
        == "fast_domain.arq.worker.WorkerSettings"
    )
    with pytest.raises(ValueError, match="worker_module must be a dotted Python path"):
        launcher.validate_worker_module("worker; exit 1")


def test_cli_parses_worker_options(monkeypatch, tmp_path: Path):
    run_worker = Mock(return_value=0)
    monkeypatch.setattr(launcher, "run_worker", run_worker)

    result = launcher.main(
        [
            "--module",
            "custom.worker.Settings",
            "--no-cron",
            "--log-dir",
            str(tmp_path),
            "--drain-timeout",
            "12.5",
            "--log-retention-days",
            "7",
        ]
    )

    assert result == 0
    run_worker.assert_called_once_with(
        "custom.worker.Settings",
        cron_enabled=False,
        log_dir=tmp_path,
        drain_timeout=12.5,
        log_retention_days=7,
    )


def test_run_worker_rolls_log_over_when_handler_date_changes(monkeypatch, tmp_path: Path):
    log_dates = iter(
        [date(2026, 10, 11), date(2026, 10, 11), date(2026, 10, 12)]
    )
    monkeypatch.setattr(
        launcher.DateNamedDailyFileHandler,
        "_today",
        lambda self: next(log_dates),
    )
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: CompletedProcess(
            0,
            io.StringIO("before midnight\nafter midnight\n"),
        ),
    )
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())

    result = launcher.run_worker("valid.worker.Settings", log_dir=tmp_path)

    assert result == 0
    assert (tmp_path / "arq-worker_2026-10-11.log").read_text(encoding="utf-8") == (
        "before midnight\n"
    )
    assert (tmp_path / "arq-worker_2026-10-12.log").read_text(encoding="utf-8") == (
        "after midnight\n"
    )


def test_run_worker_prunes_logs_beyond_retention_days(monkeypatch, tmp_path: Path):
    today = date.today()
    log_dates = [today - timedelta(days=2), today - timedelta(days=1)]
    for log_date in log_dates:
        (tmp_path / f"arq-worker_{log_date:%Y-%m-%d}.log").write_text(
            "old output\n",
            encoding="utf-8",
        )
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: CompletedProcess(0, io.StringIO()),
    )
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())

    result = launcher.run_worker(
        "valid.worker.Settings",
        log_dir=tmp_path,
        log_retention_days=2,
    )

    assert result == 0
    assert not (tmp_path / f"arq-worker_{log_dates[0]:%Y-%m-%d}.log").exists()
    assert (tmp_path / f"arq-worker_{log_dates[1]:%Y-%m-%d}.log").exists()
    assert (tmp_path / f"arq-worker_{today:%Y-%m-%d}.log").exists()


def _launch_child(monkeypatch, tmp_path: Path, script: str, drain_timeout: float = 2.0):
    real_popen = subprocess.Popen

    def fake_popen(command, **kwargs):
        if command[1:3] == ["-m", "arq"]:
            return real_popen([sys.executable, "-c", script], **kwargs)
        return real_popen(command, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher, "ensure_redis_running", Mock())
    return launcher.run_worker(
        "test.worker.Settings",
        log_dir=tmp_path,
        drain_timeout=drain_timeout,
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group signal forwarding")
@pytest.mark.parametrize(
    ("requested_signal", "expected_exit_code"),
    [(signal.SIGTERM, 143), (signal.SIGINT, 130)],
)
def test_stop_signal_is_forwarded_and_mapped(
    monkeypatch,
    tmp_path: Path,
    requested_signal: signal.Signals,
    expected_exit_code: int,
):
    child_script = """
import signal
import sys
import time

def stop(*_args):
    sys.exit(0)

signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
while True:
    time.sleep(0.05)
"""
    timer = threading.Timer(0.5, lambda: signal.raise_signal(requested_signal))
    timer.start()
    try:
        result = _launch_child(monkeypatch, tmp_path, child_script)
    finally:
        timer.cancel()
        timer.join()

    assert result == expected_exit_code


@pytest.mark.skipif(os.name != "nt", reason="Windows CTRL_BREAK process-group forwarding")
def test_windows_stop_uses_ctrl_break_and_maps_to_143(monkeypatch, tmp_path: Path):
    child_script = """
import signal
import sys
import time

def stop(*_args):
    sys.exit(0)

signal.signal(signal.SIGBREAK, stop)
while True:
    time.sleep(0.05)
"""
    timer = threading.Timer(0.5, lambda: signal.raise_signal(signal.SIGTERM))
    timer.start()
    try:
        result = _launch_child(monkeypatch, tmp_path, child_script)
    finally:
        timer.cancel()
        timer.join()

    assert result == 143


def test_drain_timeout_kills_child_process_group(monkeypatch, tmp_path: Path):
    child_script = """
import signal
import time

signal.signal(signal.SIGTERM, signal.SIG_IGN)
if hasattr(signal, "SIGBREAK"):
    signal.signal(signal.SIGBREAK, signal.SIG_IGN)
time.sleep(60)
"""
    timer = threading.Timer(0.5, lambda: signal.raise_signal(signal.SIGTERM))
    timer.start()
    started_at = time.monotonic()
    try:
        result = _launch_child(monkeypatch, tmp_path, child_script, drain_timeout=0.3)
    finally:
        timer.cancel()
        timer.join()

    assert result == 143
    assert time.monotonic() - started_at < 10


class AsciiStdout:
    """Stdout whose strict encoding rejects non-ASCII text, like a cp932 pipe."""

    encoding = "ascii"

    def __init__(self) -> None:
        self.written: list[str] = []

    def write(self, text: str) -> int:
        if not text.isascii():
            raise UnicodeEncodeError("ascii", text, 0, 1, "ordinal not in range(128)")
        self.written.append(text)
        return len(text)

    def flush(self) -> None:
        pass


class BrokenPipeStdout:
    """Stdout whose consumer has gone away."""

    encoding = "utf-8"

    def __init__(self) -> None:
        self.write_calls = 0

    def write(self, text: str) -> int:
        self.write_calls += 1
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self) -> None:
        pass


_STOPPABLE_CHILD = """
import signal
import sys
import time

def stop(*_args):
    sys.exit(0)

for name in ("SIGTERM", "SIGBREAK"):
    if hasattr(signal, name):
        signal.signal(getattr(signal, name), stop)
print("ready", flush=True)
while True:
    time.sleep(0.05)
"""

_STUBBORN_CHILD = """
import signal
import time

for name in ("SIGTERM", "SIGBREAK"):
    if hasattr(signal, name):
        signal.signal(getattr(signal, name), signal.SIG_IGN)
print("ready", flush=True)
time.sleep(60)
"""


def _daily_log_text(log_dir: Path) -> str:
    log_path = log_dir / f"arq-worker_{date.today():%Y-%m-%d}.log"
    return log_path.read_text(encoding="utf-8")


def test_stdout_encoding_error_replaces_characters_and_keeps_mirroring(
    monkeypatch,
    tmp_path: Path,
):
    child_script = r"""
import sys

for text in ("alpha", "cafeé → ready", "omega"):
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
sys.exit(5)
"""
    stdout = AsciiStdout()
    monkeypatch.setattr(sys, "stdout", stdout)

    result = _launch_child(monkeypatch, tmp_path, child_script)

    assert result == 5
    assert stdout.written == ["alpha\n", "cafe? ? ready\n", "omega\n"]
    assert _daily_log_text(tmp_path) == "alpha\ncafeé → ready\nomega\n"


def test_stdout_oserror_disables_mirror_once_and_keeps_daily_log(
    monkeypatch,
    tmp_path: Path,
    caplog,
):
    child_script = """
import sys

for text in ("alpha", "beta", "gamma"):
    print(text, flush=True)
sys.exit(5)
"""
    stdout = BrokenPipeStdout()
    monkeypatch.setattr(sys, "stdout", stdout)
    caplog.set_level(logging.WARNING, logger=launcher.logger.name)

    result = _launch_child(monkeypatch, tmp_path, child_script)

    assert result == 5
    assert stdout.write_calls == 1
    assert _daily_log_text(tmp_path) == "alpha\nbeta\ngamma\n"
    warnings = [
        record
        for record in caplog.records
        if record.name == launcher.logger.name and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "BrokenPipeError" in warnings[0].getMessage()


@pytest.mark.parametrize(
    "child_script",
    [_STOPPABLE_CHILD, _STUBBORN_CHILD],
    ids=("worker-stops", "worker-ignores-stop"),
)
def test_stop_request_is_honoured_after_stdout_mirror_failure(
    monkeypatch,
    tmp_path: Path,
    child_script: str,
):
    monkeypatch.setattr(sys, "stdout", BrokenPipeStdout())
    timer = threading.Timer(0.5, lambda: signal.raise_signal(signal.SIGTERM))
    timer.start()
    started_at = time.monotonic()
    try:
        result = _launch_child(monkeypatch, tmp_path, child_script, drain_timeout=0.3)
    finally:
        timer.cancel()
        timer.join()

    assert result == 143
    assert time.monotonic() - started_at < 10
    assert _daily_log_text(tmp_path) == "ready\n"


@pytest.mark.parametrize(
    ("child_script", "expects_marker"),
    [(_STOPPABLE_CHILD, True), (_STUBBORN_CHILD, False)],
    ids=("worker-stops", "worker-ignores-stop"),
)
def test_loop_failure_stops_worker_before_reraising(
    monkeypatch,
    tmp_path: Path,
    child_script: str,
    expects_marker: bool,
):
    marker = tmp_path / "stopped.marker"
    child_script = child_script.replace(
        "    sys.exit(0)",
        f"    open({str(marker)!r}, 'w').close()\n    sys.exit(0)",
    )
    emitted: list[str] = []

    def failing_emit(self, record):
        emitted.append(record.getMessage())
        raise RuntimeError("sink exploded")

    monkeypatch.setattr(launcher.DateNamedDailyFileHandler, "emit", failing_emit)
    previous_handler = signal.getsignal(signal.SIGTERM)
    started_at = time.monotonic()

    with pytest.raises(RuntimeError, match="sink exploded"):
        _launch_child(monkeypatch, tmp_path, child_script, drain_timeout=0.3)

    assert emitted == ["ready\n"]
    assert time.monotonic() - started_at < 10
    assert marker.exists() is expects_marker
    assert signal.getsignal(signal.SIGTERM) == previous_handler
