"""Duplicate TaskLog locking helpers."""

import hashlib
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from sqlalchemy import text


class TaskAlreadyRunningError(Exception):
    """Task is already running."""


class TaskResourceBusyError(TaskAlreadyRunningError):
    """A declared task resource is already held by another active task."""


_DUPLICATE_GUARD_LOCK = threading.Lock()
_DUPLICATE_GUARD_LOCKS: dict[str, threading.Lock] = {}


@contextmanager
def acquire_local_duplicate_guards(guard_keys: list[str]) -> Iterator[None]:
    """Serialize duplicate checks from this process in deterministic key order."""
    keys = sorted(set(guard_keys))
    locks = [_get_duplicate_guard_lock(key) for key in keys]
    for lock in locks:
        lock.acquire()
    try:
        yield
    finally:
        for lock in reversed(locks):
            lock.release()


def acquire_database_duplicate_guards(session: Any, guard_keys: list[str]) -> None:
    """Acquire PostgreSQL advisory transaction locks in deterministic key order."""
    for key in sorted(set(guard_keys)):
        _acquire_database_duplicate_guard(session, key)


@contextmanager
def acquire_duplicate_guards(session: Any, guard_keys: list[str]) -> Iterator[None]:
    """Serialize duplicate checks locally and with PostgreSQL advisory locks."""
    with acquire_local_duplicate_guards(guard_keys):
        acquire_database_duplicate_guards(session, guard_keys)
        yield


def _get_duplicate_guard_lock(task_name: str) -> threading.Lock:
    with _DUPLICATE_GUARD_LOCK:
        lock = _DUPLICATE_GUARD_LOCKS.get(task_name)
        if lock is None:
            lock = threading.Lock()
            _DUPLICATE_GUARD_LOCKS[task_name] = lock
        return lock


def _advisory_lock_key(task_name: str) -> int:
    digest = hashlib.blake2b(
        task_name.encode("utf-8"),
        digest_size=8,
        person=b"fastdom",
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


def _acquire_database_duplicate_guard(session: Any, task_name: str) -> None:
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return

    session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": _advisory_lock_key(task_name)},
    )
