"""Child-process group helpers shared by invoke, arq and yt-dlp execution.

Standard library, `psutil` and `ctypes` only, so infrastructure packages such
as `fast_domain.ytdlp` can spawn and kill process trees without importing the
invoke manager or service layers.
"""

from __future__ import annotations

import ctypes
import logging
import os
import signal
import subprocess
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

import psutil  # Required runtime dependency; invoke process identity relies on it.

logger = logging.getLogger(__name__)

_kernel32: Any = None


@dataclass
class ProcessIdentity:
    pid: int
    create_time: float
    process: psutil.Process
    windows_handle: int | None = None


def kill_process_group(
    process: Any,
    process_identity: ProcessIdentity | None = None,
    process_children: list[psutil.Process] | None = None,
) -> None:
    # A Windows handle pins the recorded pid until cleanup. If an unpinned
    # recorded pid is gone, Windows skips pid-based killing, while POSIX still
    # targets the group; both skip a positively mismatched creation time.
    identity_matches = process_identity_matches(process_identity)
    if identity_matches is False:
        return
    if is_windows():
        kill_windows_process_tree(
            process,
            process_identity,
            process_children,
        )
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
    process: Any,
    sig: signal.Signals,
) -> None:
    os.killpg(process.pid, sig)


def kill_windows_process_tree(
    process: Any,
    process_identity: ProcessIdentity | None = None,
    process_children: list[psutil.Process] | None = None,
) -> None:
    if process_identity is not None:
        identity_matches = process_identity_matches(process_identity)
        if identity_matches is False:
            return
        if identity_matches is None and not getattr(
            process_identity,
            "windows_handle",
            None,
        ):
            return
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with suppress(FileNotFoundError, ProcessLookupError):
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=creationflags,
        )
    if process_children is None:
        children_identity = process_identity or capture_process_identity(process)
        try:
            process_children = get_windows_process_children(children_identity)
        finally:
            if process_identity is None:
                close_process_identity(children_identity)
    for child in process_children:
        with suppress(Exception):
            child.kill()
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()


def capture_process_identity(process: Any) -> ProcessIdentity | None:
    pid = getattr(process, "pid", None)
    if pid is None:
        return None
    try:
        identity_process = psutil.Process(pid)
        create_time = identity_process.create_time()
    except (psutil.Error, ProcessLookupError):
        return None
    return ProcessIdentity(
        pid=pid,
        create_time=create_time,
        process=identity_process,
        windows_handle=open_windows_process_handle(pid),
    )


def process_identity_matches(
    process_identity: ProcessIdentity | None,
) -> bool | None:
    if process_identity is None:
        return None
    try:
        current_process = psutil.Process(process_identity.pid)
        return current_process.create_time() == process_identity.create_time
    except (psutil.NoSuchProcess, ProcessLookupError):
        return None
    except psutil.Error:
        # AccessDenied and other indeterminate errors fail closed: without a
        # verified identity, pid-based killing could target an unrelated process.
        return False


def get_windows_process_children(
    process_identity: ProcessIdentity | None,
) -> list[psutil.Process]:
    if process_identity is None:
        return []
    try:
        return process_identity.process.children(recursive=True)
    except (psutil.Error, ProcessLookupError):
        return []


def open_windows_process_handle(pid: int) -> int | None:
    if not is_windows():
        return None

    handle = _get_kernel32().OpenProcess(0x1000, False, pid)
    if not handle:
        logger.warning(
            "OpenProcess failed while pinning subprocess pid %s (error %s)",
            pid,
            ctypes.get_last_error(),
        )
        return None
    return handle


def close_process_identity(process_identity: ProcessIdentity | None) -> None:
    if process_identity is None or process_identity.windows_handle is None:
        return

    _get_kernel32().CloseHandle(process_identity.windows_handle)
    process_identity.windows_handle = None


def _get_kernel32() -> Any:
    global _kernel32
    if _kernel32 is None:
        _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _kernel32.OpenProcess.argtypes = [
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        _kernel32.OpenProcess.restype = ctypes.c_void_p
        _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        _kernel32.CloseHandle.restype = ctypes.c_int
    return _kernel32
