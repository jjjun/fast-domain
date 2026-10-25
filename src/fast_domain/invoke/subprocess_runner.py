from __future__ import annotations

import asyncio
import codecs
import json
import logging
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any

from invoke import Task

from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
)
from fast_domain.invoke.io_capture import BoundedCaptureWriter
from fast_domain.invoke.manager import (
    TaskAlreadyRunningError,
    TaskLogManager,
    TaskResourceBusyError,
)
from fast_domain.invoke.result_sanitization import (
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    normalize_max_stored_message_chars,
    sanitize_task_message,
)
from fast_domain.invoke.service import (
    TaskExecutionResult,
    TaskNotApiEnabledError,
    get_task_tracking_settings,
)

# The process-group helpers live in `fast_domain.process_control`; they stay
# importable from here for the arq launcher and existing callers.
from fast_domain.process_control import (
    ProcessIdentity,  # noqa: F401
    capture_process_identity,
    close_process_identity,
    get_subprocess_process_group_kwargs,
    get_windows_process_children,
    is_windows,
    kill_process_group,
    kill_windows_process_tree,  # noqa: F401
    send_process_group_signal,
)

logger = logging.getLogger(__name__)

CANCELLATION_GRACE_PERIOD_SECONDS = 5


async def execute_task_in_subprocess(
    task_obj: Task,
    *,
    task_name: str,
    kwargs: dict,
    require_api_enabled: bool,
    tracking_mode: str,
    task_log_id: int | None = None,
    timeout_seconds: Any = None,
    task_log_option_json: dict[str, Any] | None = None,
) -> TaskExecutionResult:
    max_message_chars = normalize_max_stored_message_chars(
        get_task_tracking_settings().get(
            "max_stored_message_chars",
            DEFAULT_MAX_STORED_MESSAGE_CHARS,
        )
    )
    temp_dir = Path(tempfile.mkdtemp(prefix="fast-domain-invoke-"))
    input_path = temp_dir / "input.json"
    task_log_id_path = temp_dir / "task-log-id"
    output_path = temp_dir / "result.json"
    command = _build_runner_command(input_path, output_path)

    try:
        with input_path.open("w", encoding="utf-8") as input_file:
            json.dump(
                {
                    "task_name": task_name,
                    "kwargs": kwargs,
                    "require_api_enabled": require_api_enabled,
                    "tracking_mode": tracking_mode,
                    "task_log_id": task_log_id,
                    "task_log_option_json": task_log_option_json,
                    "task_log_id_file": str(task_log_id_path),
                    "task_ref": get_task_ref(task_obj),
                },
                input_file,
            )

        try:
            return await _run_via_async_subprocess(
                command,
                output_path=output_path,
                task_log_id=task_log_id,
                task_log_id_path=task_log_id_path,
                timeout_seconds=timeout_seconds,
                max_message_chars=max_message_chars,
                task_name=task_name,
            )
        except NotImplementedError:
            # Some event loops (notably the Windows SelectorEventLoop used by
            # uvicorn) cannot spawn subprocesses. Fall back to a blocking
            # subprocess run in a worker thread so process isolation still holds
            # without requiring subprocess support on the running loop.
            return await _run_via_thread_subprocess(
                command,
                output_path=output_path,
                task_log_id=task_log_id,
                task_log_id_path=task_log_id_path,
                timeout_seconds=timeout_seconds,
                max_message_chars=max_message_chars,
            )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _build_runner_command(input_path: Path, output_path: Path) -> list[str]:
    return [
        sys.executable,
        "-m",
        "fast_domain.invoke.invoke_runner",
        "--input",
        str(input_path),
        "--output",
        str(output_path),
    ]


async def _run_via_async_subprocess(
    command: list[str],
    *,
    output_path: Path,
    task_log_id: int | None,
    task_log_id_path: Path,
    timeout_seconds: Any,
    max_message_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
    task_name: str = "unknown",
) -> TaskExecutionResult:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **get_subprocess_process_group_kwargs(),
    )
    process_identity = capture_process_identity(process)

    try:
        execution = asyncio.create_task(
            _communicate_incrementally(process, max_message_chars)
        )
        try:
            if timeout_seconds is None:
                stdout, stderr = await asyncio.shield(execution)
            else:
                stdout, stderr = await asyncio.wait_for(
                    asyncio.shield(execution),
                    timeout=float(timeout_seconds),
                )
        except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
            # Descendants are captured before cancellation because taskkill cannot
            # recover the tree after the child exits. Later descendants may be
            # missed, but retaining the known tree preserves post-reap cleanup.
            process_children = (
                get_windows_process_children(process_identity)
                if is_windows() and process_identity is not None
                else None
            )
            request_task_cancellation(process)
            with suppress(asyncio.CancelledError, asyncio.TimeoutError):
                await asyncio.wait_for(
                    asyncio.shield(execution),
                    timeout=CANCELLATION_GRACE_PERIOD_SECONDS,
                )
            if process.returncode is None:
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(
                        process.wait(),
                        timeout=CANCELLATION_GRACE_PERIOD_SECONDS,
                    )
            if not execution.done() or process.returncode is None:
                kill_process_group(process, process_identity, process_children)
            orphaned_descendant = False
            if process.returncode is None:
                try:
                    await asyncio.wait_for(
                        asyncio.shield(process.wait()),
                        timeout=CANCELLATION_GRACE_PERIOD_SECONDS,
                    )
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    orphaned_descendant = True
            try:
                await asyncio.wait_for(
                    asyncio.shield(execution),
                    timeout=CANCELLATION_GRACE_PERIOD_SECONDS,
                )
            except (asyncio.TimeoutError, asyncio.CancelledError):
                orphaned_descendant = True
            except Exception:
                pass
            if orphaned_descendant:
                _close_process_pipes(process)
                execution.cancel()
                logger.warning(
                    "Invoke subprocess cleanup exceeded its grace period; "
                    "task=%s pid=%s",
                    task_name,
                    process.pid,
                )
            cancelled_task_log_id = task_log_id or read_task_log_id(task_log_id_path)
            if cancelled_task_log_id is not None:
                mark_task_log_cancelled(
                    cancelled_task_log_id,
                    exc,
                    timeout_seconds=timeout_seconds,
                    orphaned_descendant=orphaned_descendant,
                )
            raise
    finally:
        close_process_identity(process_identity)

    try:
        _raise_for_returncode(
            process.returncode,
            stdout,
            stderr,
            max_chars=max_message_chars,
        )
    except InvokeSubprocessError as exc:
        failed_task_log_id = task_log_id or read_task_log_id(task_log_id_path)
        if failed_task_log_id is not None:
            mark_task_log_failed(failed_task_log_id, exc)
        raise
    return _load_result_payload(output_path)


async def _communicate_incrementally(
    process: Any,
    max_chars: int,
) -> tuple[bytes, bytes]:
    if (
        not hasattr(process, "stdout")
        or process.stdout is None
        or not hasattr(process, "stderr")
        or process.stderr is None
    ):
        return await process.communicate()

    stdout_writer = BoundedCaptureWriter(max_chars)
    stderr_writer = BoundedCaptureWriter(max_chars)
    stdout_task = asyncio.create_task(
        _drain_async_stream(process.stdout, stdout_writer)
    )
    stderr_task = asyncio.create_task(
        _drain_async_stream(process.stderr, stderr_writer)
    )
    await process.wait()
    await asyncio.gather(stdout_task, stderr_task)
    return stdout_writer.getvalue().encode(), stderr_writer.getvalue().encode()


def _close_process_pipes(process: Any) -> None:
    try:
        transport = process._transport
    except AttributeError:
        return

    for fd in (1, 2):
        with suppress(AttributeError, OSError, RuntimeError):
            pipe_transport = transport.get_pipe_transport(fd)
            if pipe_transport is not None:
                pipe_transport.close()


async def _drain_async_stream(stream: Any, writer: BoundedCaptureWriter) -> None:
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        writer.write(decoder.decode(chunk))
    writer.write(decoder.decode(b"", final=True))


async def _run_via_thread_subprocess(
    command: list[str],
    *,
    output_path: Path,
    task_log_id: int | None,
    task_log_id_path: Path,
    timeout_seconds: Any,
    max_message_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> TaskExecutionResult:
    loop = asyncio.get_running_loop()
    runner = BlockingSubprocessRunner(command, max_chars=max_message_chars)
    completed_future = loop.run_in_executor(None, runner.run)
    try:
        if timeout_seconds is None:
            completed = await asyncio.shield(completed_future)
        else:
            completed = await asyncio.wait_for(
                asyncio.shield(completed_future),
                timeout=float(timeout_seconds),
            )
    except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
        runner.request_cancellation()
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(completed_future), timeout=5)
        if runner.returncode is None:
            runner.kill()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(completed_future), timeout=5)
        cancelled_task_log_id = task_log_id or read_task_log_id(task_log_id_path)
        if cancelled_task_log_id is not None:
            mark_task_log_cancelled(
                cancelled_task_log_id,
                exc,
                timeout_seconds=timeout_seconds,
            )
        raise

    try:
        _raise_for_returncode(
            completed.returncode,
            completed.stdout,
            completed.stderr,
            max_chars=max_message_chars,
        )
    except InvokeSubprocessError as exc:
        failed_task_log_id = task_log_id or read_task_log_id(task_log_id_path)
        if failed_task_log_id is not None:
            mark_task_log_failed(failed_task_log_id, exc)
        raise
    return _load_result_payload(output_path)


def _drain_blocking_stream(stream: Any, writer: BoundedCaptureWriter) -> None:
    if stream is None:
        return
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            writer.write(decoder.decode(chunk))
        writer.write(decoder.decode(b"", final=True))
    finally:
        stream.close()


class BlockingSubprocessRunner:
    def __init__(
        self,
        command: list[str],
        *,
        max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
    ):
        self.command = command
        self.max_chars = max_chars
        self.process: subprocess.Popen[bytes] | None = None

    @property
    def returncode(self) -> int | None:
        if self.process is None:
            return None
        return self.process.poll()

    def run(self) -> subprocess.CompletedProcess:
        self.process = subprocess.Popen(
            self.command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **get_subprocess_process_group_kwargs(),
        )
        stdout_writer = BoundedCaptureWriter(self.max_chars)
        stderr_writer = BoundedCaptureWriter(self.max_chars)
        threads = [
            threading.Thread(
                target=_drain_blocking_stream,
                args=(self.process.stdout, stdout_writer),
                daemon=True,
            ),
            threading.Thread(
                target=_drain_blocking_stream,
                args=(self.process.stderr, stderr_writer),
                daemon=True,
            ),
        ]
        for thread in threads:
            thread.start()
        self.process.wait()
        for thread in threads:
            thread.join()
        return subprocess.CompletedProcess(
            self.command,
            self.process.returncode,
            stdout_writer.getvalue().encode(),
            stderr_writer.getvalue().encode(),
        )

    def terminate(self) -> None:
        if self.process is not None:
            terminate_process_group(self.process)

    def request_cancellation(self) -> None:
        if self.process is not None:
            request_task_cancellation(self.process)

    def kill(self) -> None:
        if self.process is not None:
            kill_process_group(self.process)


class InvokeSubprocessError(RuntimeError):
    pass


def _raise_for_returncode(
    returncode: int | None,
    stdout: bytes | None,
    stderr: bytes | None,
    *,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> None:
    if returncode == 0:
        return
    stdout_text = sanitize_task_message(
        (stdout or b"").decode(errors="replace"),
        max_chars,
    )
    stderr_text = sanitize_task_message(
        (stderr or b"").decode(errors="replace"),
        max_chars,
    )
    raise InvokeSubprocessError(
        "Invoke subprocess failed "
        f"(exit={returncode}, stdout={stdout_text!r}, "
        f"stderr={stderr_text!r})"
    )


def _load_result_payload(output_path: Path) -> TaskExecutionResult:
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    if payload.get("exception"):
        raise_subprocess_error(payload)
    return TaskExecutionResult(**payload)


def raise_subprocess_error(payload: dict) -> None:
    exception_name = payload.get("exception")
    message = str(payload.get("message") or "")

    if exception_name == "TaskAlreadyRunningError":
        raise TaskAlreadyRunningError(message)
    if exception_name == "TaskResourceBusyError":
        raise TaskResourceBusyError(message)
    if exception_name == "TaskNotApiEnabledError":
        raise TaskNotApiEnabledError(message)
    if exception_name == "InvalidTaskExecutionParametersError":
        raise InvalidTaskExecutionParametersError(
            message,
            unknown_parameters=list(payload.get("unknown_parameters") or []),
            allowed_parameters=list(payload.get("allowed_parameters") or []),
        )

    raise RuntimeError(f"Invoke subprocess failed with {exception_name}: {message}")


def mark_task_log_cancelled(
    task_log_id: int,
    exception: BaseException,
    *,
    timeout_seconds: Any = None,
    orphaned_descendant: bool = False,
) -> None:
    manager = TaskLogManager(get_task_tracking_settings())
    timed_out = isinstance(exception, asyncio.TimeoutError)
    manager.update_error(
        task_log_id,
        exception,
        (
            f"Invoke task timed out after {float(timeout_seconds):g} seconds"
            if timed_out and timeout_seconds is not None
            else "Arq invoke job was cancelled"
        ),
    )
    manager.record_cancellation(
        task_log_id,
        timed_out=timed_out,
        orphaned_descendant=orphaned_descendant,
    )
    if timed_out:
        manager.record_timeout(task_log_id, timeout_seconds)
    elif timeout_seconds is not None:
        manager.record_cancel_delivery_lag(
            task_log_id,
            exception,
            timeout_seconds,
        )
    manager.finalize(task_log_id)


def mark_task_log_failed(task_log_id: int, exception: BaseException) -> None:
    manager = TaskLogManager(get_task_tracking_settings())
    manager.update_error(task_log_id, exception, str(exception))
    manager.finalize(task_log_id)


def terminate_process_group(process: Any) -> None:
    if process.returncode is not None:
        return
    if is_windows():
        terminate_windows_process_tree(process)
        return
    with suppress(ProcessLookupError):
        send_process_group_signal(process, signal.SIGTERM)


def request_task_cancellation(process: Any) -> None:
    if process.returncode is not None:
        return
    if is_windows():
        with suppress(OSError, ProcessLookupError):
            process.send_signal(signal.CTRL_BREAK_EVENT)
        return
    with suppress(ProcessLookupError):
        send_process_group_signal(process, signal.SIGTERM)


def terminate_windows_process_tree(process: Any) -> None:
    process_identity = capture_process_identity(process)
    try:
        for child in get_windows_process_children(process_identity):
            with suppress(Exception):
                child.terminate()
    finally:
        close_process_identity(process_identity)
    with suppress(ProcessLookupError):
        process.terminate()


def read_task_log_id(path: Path) -> int | None:
    try:
        raw_value = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    if not raw_value:
        return None
    return int(raw_value)


def unlink_temp_file(path: Path) -> None:
    with suppress(FileNotFoundError):
        path.unlink()


def get_task_ref(task_obj: Task) -> dict[str, str] | None:
    body = getattr(task_obj, "body", None)
    module_name = getattr(body, "__module__", None)
    qualified_name = getattr(body, "__qualname__", None)
    if not module_name or not qualified_name:
        return None
    return {
        "module": module_name,
        "body_qualname": qualified_name,
    }
