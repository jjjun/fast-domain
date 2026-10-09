"""Unit tests for the invoke subprocess runner."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from fast_domain.invoke import service as invoke_service
from fast_domain.invoke import task
from fast_domain.invoke.service import TaskExecutionResult
from fast_domain.invoke.subprocess_runner import (
    InvokeSubprocessError,
    ProcessIdentity,
    _run_via_async_subprocess,
    _run_via_thread_subprocess,
    execute_task_in_subprocess,
    get_subprocess_process_group_kwargs,
    kill_process_group,
    kill_windows_process_tree,
    mark_task_log_cancelled,
    terminate_process_group,
)
from tests.support.invoke import make_fake_task_log_manager


def psutil_stub(process_factory):
    return SimpleNamespace(
        Process=process_factory,
        Error=psutil.Error,
        NoSuchProcess=psutil.NoSuchProcess,
        AccessDenied=psutil.AccessDenied,
    )


def test_subprocess_timeout_records_deterministic_metadata(monkeypatch):

    FakeTaskLogManager, calls = make_fake_task_log_manager()
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )

    mark_task_log_cancelled(123, asyncio.TimeoutError(), timeout_seconds=12.5)

    assert calls == [
        (123, "TimeoutError", "Invoke task timed out after 12.5 seconds"),
        ("cancellation", 123, True),
        ("timeout", 123, 12.5),
        ("finalize", 123),
    ]


async def test_subprocess_timeout_bounds_orphan_cleanup_and_releases_sync_slot(
    monkeypatch, caplog
):
    class NeverEndingStream:
        def __init__(self, release):
            self.release = release

        async def read(self, size):
            await self.release.wait()

    class PipeTransport:
        def __init__(self, fd):
            self.fd = fd
            self.closed = False

        def close(self):
            self.closed = True

    class ProcessTransport:
        def __init__(self):
            self.pipes = {1: PipeTransport(1), 2: PipeTransport(2)}

        def get_pipe_transport(self, fd):
            return self.pipes[fd]

    class FakeProcess:
        pid = 4321

        def __init__(self):
            self.returncode = None
            self._transport = ProcessTransport()
            self.pipe_release = asyncio.Event()
            self.wait_release = asyncio.Event()
            self.stdout = NeverEndingStream(self.pipe_release)
            self.stderr = NeverEndingStream(self.pipe_release)

        async def wait(self):
            await self.wait_release.wait()

        def release_waits(self):
            self.returncode = 0
            self.wait_release.set()
            self.pipe_release.set()

    process = FakeProcess()
    cancellation_calls = []

    @task(api_enabled=True)
    def hanging_task(c):
        pass

    async def create_subprocess_exec(*command, **kwargs):
        input_path = Path(command[command.index("--input") + 1])
        input_data = json.loads(input_path.read_text(encoding="utf-8"))
        Path(input_data["task_log_id_file"]).write_text("42", encoding="utf-8")
        return process

    def kill_process_group(*args):
        process.returncode = 0
        process.wait_release.set()

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.CANCELLATION_GRACE_PERIOD_SECONDS",
        0.02,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.capture_process_identity",
        lambda process: None,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.request_task_cancellation",
        lambda process: None,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.kill_process_group",
        kill_process_group,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.mark_task_log_cancelled",
        lambda task_log_id, exception, **kwargs: cancellation_calls.append(
            (task_log_id, kwargs)
        ),
    )
    monkeypatch.setattr(invoke_service, "get_task_by_name", lambda name: hanging_task)
    monkeypatch.setattr(invoke_service.config.tasks, "sync_timeout_seconds", 0.01)
    monkeypatch.setattr(invoke_service.config.tasks, "sync_max_concurrency", 1)
    started_at = time.monotonic()
    timeout_handle = asyncio.get_running_loop().call_later(0.5, process.release_waits)

    try:
        with pytest.raises(asyncio.TimeoutError):
            await invoke_service.execute_invoke_task_in_subprocess("hanging-task")
    finally:
        timeout_handle.cancel()
        process.release_waits()

    assert time.monotonic() - started_at < 0.45
    assert invoke_service._active_sync_executions == 0
    assert all(pipe.closed for pipe in process._transport.pipes.values())
    assert cancellation_calls == [
        (42, {"timeout_seconds": 0.01, "orphaned_descendant": True})
    ]
    assert "task=hanging-task" in caplog.text
    assert "pid=4321" in caplog.text


def test_subprocess_cancellation_records_marker_without_declared_timeout(
    monkeypatch,
):

    FakeTaskLogManager, calls = make_fake_task_log_manager()
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )

    mark_task_log_cancelled(123, asyncio.CancelledError())

    assert calls == [
        (123, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 123, False),
        ("finalize", 123),
    ]


async def test_subprocess_runner_uses_private_ipc_directory(
    monkeypatch,
    tmp_path,
):
    @task
    def private_ipc_task(c):
        pass

    private_dir = tmp_path / "invoke-ipc"
    seen_paths = {}

    def fake_mkdtemp(*, prefix):
        assert prefix == "fast-domain-invoke-"
        private_dir.mkdir()
        return str(private_dir)

    class FakeProcess:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def fake_create_subprocess_exec(*args, **kwargs):
        input_path = Path(args[args.index("--input") + 1])
        output_path = Path(args[args.index("--output") + 1])
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        task_log_id_path = Path(payload["task_log_id_file"])
        output_path.write_text(
            json.dumps(TaskExecutionResult(status="success").to_dict()),
            encoding="utf-8",
        )
        seen_paths.update(
            {
                "input": input_path,
                "task_log_id": task_log_id_path,
                "output": output_path,
                "process_group_kwargs": {
                    key: kwargs[key]
                    for key in ("creationflags", "start_new_session")
                    if key in kwargs
                },
            }
        )
        return FakeProcess()

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.tempfile.mkdtemp",
        fake_mkdtemp,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )

    result = await execute_task_in_subprocess(
        private_ipc_task,
        task_name="ops.private-ipc-task",
        kwargs={"secret": "value"},
        require_api_enabled=False,
        tracking_mode="task",
    )

    assert result.status == "success"
    expected_process_group_kwargs = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    assert seen_paths == {
        "input": private_dir / "input.json",
        "task_log_id": private_dir / "task-log-id",
        "output": private_dir / "result.json",
        "process_group_kwargs": expected_process_group_kwargs,
    }
    assert not private_dir.exists()


async def test_subprocess_runner_falls_back_when_loop_lacks_subprocess(
    monkeypatch,
    tmp_path,
):
    """Loops without subprocess support (Windows Selector) use the thread path."""

    @task
    def fallback_task(c):
        pass

    private_dir = tmp_path / "invoke-ipc"

    def fake_mkdtemp(*, prefix):
        private_dir.mkdir()
        return str(private_dir)

    async def fake_create_subprocess_exec(*args, **kwargs):
        raise NotImplementedError

    class FakeBlockingSubprocessRunner:
        def __init__(self, command, *, max_chars):
            self.command = command
            self.max_chars = max_chars

        def run(self):
            output_path = Path(self.command[self.command.index("--output") + 1])
            output_path.write_text(
                json.dumps(TaskExecutionResult(status="success").to_dict()),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(self.command, 0, b"", b"")

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.tempfile.mkdtemp",
        fake_mkdtemp,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.BlockingSubprocessRunner",
        FakeBlockingSubprocessRunner,
    )

    result = await execute_task_in_subprocess(
        fallback_task,
        task_name="ops.fallback-task",
        kwargs={},
        require_api_enabled=False,
        tracking_mode="task",
    )

    assert result.status == "success"
    assert not private_dir.exists()


async def test_subprocess_runner_marks_child_log_on_nonzero_exit(monkeypatch):
    @task(track=True)
    def scheduled_task(c):
        pass

    class FakeProcess:
        returncode = 137

        async def communicate(self):
            return b"", b"oom killed"


    async def fake_create_subprocess_exec(*args, **kwargs):
        input_path = Path(args[args.index("--input") + 1])
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        Path(payload["task_log_id_file"]).write_text("456", encoding="utf-8")
        return FakeProcess()

    FakeTaskLogManager, calls = make_fake_task_log_manager()

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )

    with pytest.raises(RuntimeError, match="exit=137"):
        await execute_task_in_subprocess(
            scheduled_task,
            task_name="ops.scheduled-task",
            kwargs={},
            require_api_enabled=False,
            tracking_mode="task",
        )

    assert calls == [
        (
            456,
            "InvokeSubprocessError",
            "Invoke subprocess failed (exit=137, stdout='', stderr='oom killed')",
        ),
        ("finalize", 456),
    ]


async def test_thread_subprocess_runner_marks_log_on_cancel(monkeypatch, tmp_path):
    class FakeBlockingSubprocessRunner:
        instances = []

        def __init__(self, command, *, max_chars):
            self.command = command
            self.max_chars = max_chars
            self.returncode = None
            self.started = threading.Event()
            self.release = threading.Event()
            FakeBlockingSubprocessRunner.instances.append(self)

        def run(self):
            self.started.set()
            self.release.wait(timeout=5)
            self.returncode = -signal.SIGTERM
            return subprocess.CompletedProcess(self.command, self.returncode, b"", b"")

        def request_cancellation(self):
            calls.append(("request_cancellation", self.command))
            self.release.set()

        def kill(self):
            calls.append(("kill", self.command))
            self.release.set()


    FakeTaskLogManager, calls = make_fake_task_log_manager()

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.BlockingSubprocessRunner",
        FakeBlockingSubprocessRunner,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )

    run_task = asyncio.create_task(
        _run_via_thread_subprocess(
            [sys.executable, "-c", "pass"],
            output_path=tmp_path / "result.json",
            task_log_id=123,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=30,
        )
    )

    while not FakeBlockingSubprocessRunner.instances:
        await asyncio.sleep(0)
    await asyncio.to_thread(FakeBlockingSubprocessRunner.instances[0].started.wait, 1)

    run_task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await run_task

    assert calls == [
        ("request_cancellation", [sys.executable, "-c", "pass"]),
        (123, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 123, False),
        ("lag", 123, "CancelledError", 30),
        ("finalize", 123),
    ]


async def test_subprocess_runner_terminates_group_and_marks_child_log(
    monkeypatch,
):
    @task(track=True)
    def scheduled_task(c):
        pass

    class FakeProcess:
        pid = 4321
        returncode = None

        async def communicate(self):
            raise asyncio.CancelledError()

        async def wait(self):
            self.returncode = -signal.SIGTERM


    async def fake_create_subprocess_exec(*args, **kwargs):
        input_path = Path(args[args.index("--input") + 1])
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        Path(payload["task_log_id_file"]).write_text("456", encoding="utf-8")
        process_kwargs.append(kwargs)
        return FakeProcess()

    FakeTaskLogManager, calls = make_fake_task_log_manager()
    signalled = []
    process_kwargs = []

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows", lambda: False
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda process, sig: signalled.append((process.pid, sig)),
    )

    with pytest.raises(asyncio.CancelledError):
        await execute_task_in_subprocess(
            scheduled_task,
            task_name="ops.scheduled-task",
            kwargs={},
            require_api_enabled=False,
            tracking_mode="task",
        )

    assert process_kwargs[0]["start_new_session"] is True
    assert signalled == [(4321, signal.SIGTERM)]
    assert calls == [
        (456, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 456, False, True),
        ("finalize", 456),
    ]


@pytest.mark.parametrize(
    "runner",
    [
        pytest.param(_run_via_async_subprocess, id="async-subprocess"),
        pytest.param(_run_via_thread_subprocess, id="thread-subprocess"),
    ],
)
async def test_subprocess_runners_drain_large_streams_with_bounded_failure_message(
    tmp_path, runner
):
    command = [
        sys.executable,
        "-c",
        (
            "import sys; "
            "sys.stdout.write('o' * 1000000); "
            "sys.stderr.write('e' * 1000000); "
            "raise SystemExit(7)"
        ),
    ]

    with pytest.raises(InvokeSubprocessError) as exc_info:
        await runner(
            command,
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=10,
            max_message_chars=128,
        )

    message = str(exc_info.value)
    assert len(message) < 400
    assert "...[message truncated]..." in message
    assert "exit=7" in message


async def test_async_subprocess_timeout_waits_for_process_and_readers(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.CANCELLATION_GRACE_PERIOD_SECONDS",
        0.2,
    )
    started_at = time.monotonic()

    with pytest.raises(asyncio.TimeoutError):
        await _run_via_async_subprocess(
            [
                sys.executable,
                "-c",
                "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', \"import signal, time; signal.signal(getattr(signal, 'SIGBREAK', signal.SIGTERM), signal.SIG_IGN); time.sleep(60)\"]); time.sleep(60)",
            ],
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=0.5,
            max_message_chars=128,
        )

    assert time.monotonic() - started_at < 10


async def test_async_subprocess_re_cancellation_closes_process_identity(
    monkeypatch,
    tmp_path,
):
    class FakeProcess:
        pid = 4321
        returncode = None

        async def communicate(self):
            raise asyncio.CancelledError()

        async def wait(self):
            self.returncode = 0
            raise asyncio.CancelledError()

    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
        windows_handle=123,
    )
    closed_identities = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        lambda *args, **kwargs: asyncio.sleep(0, result=FakeProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.capture_process_identity",
        lambda process: process_identity,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.close_process_identity",
        closed_identities.append,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda process, sig: None,
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_via_async_subprocess(
            [sys.executable, "-c", "pass"],
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=None,
        )

    assert closed_identities == [process_identity]


def test_windows_process_tree_kill_falls_back_when_identity_capture_failed(
    monkeypatch,
):
    process = SimpleNamespace(pid=4321, returncode=0)
    child_kills = []
    kill_time_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(
            children=lambda recursive: [
                SimpleNamespace(kill=lambda: child_kills.append(9876))
            ]
        ),
    )
    taskkill_calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: True,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.capture_process_identity",
        lambda process: kill_time_identity,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.subprocess.run",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)),
    )

    kill_process_group(process, None)

    assert len(taskkill_calls) == 1
    assert child_kills == [9876]


def test_windows_process_tree_kill_skips_reused_pid(monkeypatch):
    class ReusedProcess:
        def create_time(self):
            return 200.0

    process = SimpleNamespace(pid=4321, returncode=0)
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    taskkill_calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: ReusedProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.subprocess.run",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)),
    )

    kill_windows_process_tree(process, process_identity)

    assert taskkill_calls == []


def test_windows_process_tree_kill_fails_closed_for_access_denied(monkeypatch):
    class InaccessibleProcess:
        def create_time(self):
            raise psutil.AccessDenied(4321)

    process = SimpleNamespace(pid=4321, returncode=0)
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    taskkill_calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: InaccessibleProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.subprocess.run",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)),
    )

    kill_windows_process_tree(process, process_identity)

    assert taskkill_calls == []


def test_posix_process_group_kill_continues_when_recorded_pid_is_gone(monkeypatch):
    process = SimpleNamespace(pid=4321, returncode=0)
    sigkill = 9
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    signals = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.signal.SIGKILL",
        sigkill,
        raising=False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: (_ for _ in ()).throw(psutil.NoSuchProcess(pid))),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda target, sig: signals.append((target.pid, sig)),
    )

    kill_process_group(process, process_identity)

    assert signals == [(4321, sigkill)]


def test_posix_process_group_kill_skips_creation_time_mismatch(monkeypatch):
    class ReusedProcess:
        def create_time(self):
            return 200.0

    process = SimpleNamespace(pid=4321, returncode=0)
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    signals = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: ReusedProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda target, sig: signals.append((target.pid, sig)),
    )

    kill_process_group(process, process_identity)

    assert signals == []


@pytest.mark.skipif(os.name != "nt", reason="Windows-specific process handling")
async def test_windows_process_group_termination_kills_sleeping_child():
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
        **get_subprocess_process_group_kwargs(),
    )

    try:
        terminate_process_group(process)
        await asyncio.wait_for(process.wait(), timeout=5)
        assert process.returncode is not None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
