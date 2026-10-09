from __future__ import annotations

import socket
from typing import Any

import psutil

from fast_domain.info.models import FileDescriptorInfo


def _process_open_fd_count(process: psutil.Process) -> int | None:
    return int(process.num_fds()) if hasattr(process, "num_fds") else None


def _process_open_handle_count(process: psutil.Process) -> int | None:
    return int(process.num_handles()) if hasattr(process, "num_handles") else None


def _process_fd_limits(process: psutil.Process) -> tuple[int | None, int | None]:
    if not hasattr(process, "rlimit") or not hasattr(psutil, "RLIMIT_NOFILE"):
        return None, None
    soft, hard = process.rlimit(psutil.RLIMIT_NOFILE)
    return int(soft), int(hard)


def _connection_protocol(conn: Any) -> str:
    if conn.family == socket.AF_INET:
        family = "tcp4" if conn.type == socket.SOCK_STREAM else "udp4"
    elif conn.family == socket.AF_INET6:
        family = "tcp6" if conn.type == socket.SOCK_STREAM else "udp6"
    else:
        family = str(conn.family)
    return (
        family
        if conn.type in (socket.SOCK_STREAM, socket.SOCK_DGRAM)
        else f"{family}/{conn.type}"
    )


def _connection_local_port(conn: Any) -> str | None:
    laddr = getattr(conn, "laddr", None)
    if not laddr:
        return None
    if isinstance(laddr, tuple) and len(laddr) >= 2:
        return str(laddr[1])
    port = getattr(laddr, "port", None)
    return str(port) if port is not None else None


def _increment(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


def collect_file_descriptor_info() -> FileDescriptorInfo:
    process = psutil.Process()
    open_fd_count = open_handle_count = fd_limit_soft = fd_limit_hard = None
    errors: list[str] = []
    for label, collector in (
        ("num_fds", _process_open_fd_count),
        ("num_handles", _process_open_handle_count),
    ):
        try:
            value = collector(process)
            if label == "num_fds":
                open_fd_count = value
            else:
                open_handle_count = value
        except psutil.Error as exc:
            errors.append(f"{label} unavailable: {type(exc).__name__}")
    try:
        fd_limit_soft, fd_limit_hard = _process_fd_limits(process)
    except psutil.Error as exc:
        errors.append(f"fd limit unavailable: {type(exc).__name__}")
    try:
        connections = process.net_connections(kind="inet")
    except psutil.Error as exc:
        connections = []
        errors.append(f"net_connections unavailable: {type(exc).__name__}")
    by_status: dict[str, int] = {}
    by_protocol: dict[str, int] = {}
    by_port: dict[str, int] = {}
    for conn in connections:
        _increment(by_status, conn.status or "NONE")
        _increment(by_protocol, _connection_protocol(conn))
        if (port := _connection_local_port(conn)) is not None:
            _increment(by_port, port)
    return FileDescriptorInfo(
        process.pid,
        open_fd_count,
        open_handle_count,
        fd_limit_soft,
        fd_limit_hard,
        round(open_fd_count / fd_limit_soft, 4)
        if open_fd_count is not None and fd_limit_soft
        else None,
        len(connections),
        dict(sorted(by_status.items())),
        dict(sorted(by_protocol.items())),
        dict(sorted(by_port.items())),
        "partial" if errors else "ok",
        "; ".join(errors),
    )
