from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any

from invoke import Task

from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
)
from fast_domain.invoke.manager import TaskAlreadyRunningError, TaskLogManager
from fast_domain.invoke.service import (
    TaskExecutionResult,
    TaskNotApiEnabledError,
    get_task_tracking_settings,
)


async def execute_task_in_subprocess(
    task_obj: Task,
    *,
    task_name: str,
    kwargs: dict,
    require_api_enabled: bool,
    tracking_mode: str,
    task_log_id: int | None = None,
) -> TaskExecutionResult:
    temp_dir = Path(tempfile.mkdtemp(prefix="fast-domain-invoke-"))
    input_path = temp_dir / "input.json"
    task_log_id_path = temp_dir / "task-log-id"
    output_path = temp_dir / "result.json"

    try:
        with input_path.open("w", encoding="utf-8") as input_file:
            json.dump(
                {
                    "task_name": task_name,
                    "kwargs": kwargs,
                    "require_api_enabled": require_api_enabled,
                    "tracking_mode": tracking_mode,
                    "task_log_id": task_log_id,
                    "task_log_id_file": str(task_log_id_path),
                    "task_ref": get_task_ref(task_obj),
                },
                input_file,
            )

        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "fast_domain.invoke.invoke_runner",
            "--input",
            str(input_path),
            "--output",
            str(output_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **get_subprocess_process_group_kwargs(),
        )

        try:
            stdout, stderr = await process.communicate()
        except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
            terminate_process_group(process)
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=5)
            if process.returncode is None:
                kill_process_group(process)
                await process.wait()
            cancelled_task_log_id = task_log_id or read_task_log_id(task_log_id_path)
            if cancelled_task_log_id is not None:
                mark_task_log_cancelled(cancelled_task_log_id, exc)
            raise

        if process.returncode != 0:
            raise RuntimeError(
                "Invoke subprocess failed "
                f"(exit={process.returncode}, stdout={stdout.decode(errors='replace')!r}, "
                f"stderr={stderr.decode(errors='replace')!r})"
            )

        payload = json.loads(output_path.read_text(encoding="utf-8"))
        subprocess_error = payload.get("exception")
        if subprocess_error:
            raise_subprocess_error(payload)
        return TaskExecutionResult(**payload)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def raise_subprocess_error(payload: dict) -> None:
    exception_name = payload.get("exception")
    message = str(payload.get("message") or "")

    if exception_name == "TaskAlreadyRunningError":
        raise TaskAlreadyRunningError(message)
    if exception_name == "TaskNotApiEnabledError":
        raise TaskNotApiEnabledError(message)
    if exception_name == "InvalidTaskExecutionParametersError":
        raise InvalidTaskExecutionParametersError(
            message,
            unknown_parameters=list(payload.get("unknown_parameters") or []),
            allowed_parameters=list(payload.get("allowed_parameters") or []),
        )

    raise RuntimeError(f"Invoke subprocess failed with {exception_name}: {message}")


def mark_task_log_cancelled(task_log_id: int, exception: BaseException) -> None:
    manager = TaskLogManager(get_task_tracking_settings())
    manager.update_error(
        task_log_id,
        exception,
        "Arq invoke job was cancelled",
    )
    manager.finalize(task_log_id)


def terminate_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    if is_windows():
        terminate_windows_process_tree(process)
        return
    with suppress(ProcessLookupError):
        send_process_group_signal(process, signal.SIGTERM)


def kill_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    if is_windows():
        kill_windows_process_tree(process)
        return
    with suppress(ProcessLookupError):
        send_process_group_signal(process, signal.SIGKILL)


def get_subprocess_process_group_kwargs() -> dict[str, Any]:
    if is_windows():
        return {
            "creationflags": getattr(
                subprocess,
                "CREATE_NEW_PROCESS_GROUP",
                0,
            ),
        }
    return {"start_new_session": True}


def is_windows() -> bool:
    return os.name == "nt"


def send_process_group_signal(
    process: asyncio.subprocess.Process,
    sig: signal.Signals,
) -> None:
    os.killpg(process.pid, sig)


def terminate_windows_process_tree(process: asyncio.subprocess.Process) -> None:
    for child in get_windows_process_children(process.pid):
        with suppress(Exception):
            child.terminate()
    with suppress(ProcessLookupError):
        process.terminate()


def kill_windows_process_tree(process: asyncio.subprocess.Process) -> None:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with suppress(FileNotFoundError, ProcessLookupError):
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=creationflags,
        )
    for child in get_windows_process_children(process.pid):
        with suppress(Exception):
            child.kill()
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()


def get_windows_process_children(pid: int):
    try:
        import psutil
    except ImportError:
        return []

    try:
        return psutil.Process(pid).children(recursive=True)
    except (psutil.Error, ProcessLookupError):
        return []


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


_execute_task_in_subprocess = execute_task_in_subprocess
_get_task_ref = get_task_ref
_terminate_process_group = terminate_process_group
_kill_process_group = kill_process_group
_send_process_group_signal = send_process_group_signal
_get_subprocess_process_group_kwargs = get_subprocess_process_group_kwargs
_read_task_log_id = read_task_log_id
_unlink_temp_file = unlink_temp_file
_raise_subprocess_error = raise_subprocess_error
