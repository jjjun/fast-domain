"""IO capture utilities for invoke task execution."""

from __future__ import annotations

import io
import sys
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Generator, Literal, TextIO


@dataclass
class CapturedIO:
    """Captured stdout and stderr content."""
    stdout: io.StringIO
    stderr: io.StringIO

    def get_combined(self) -> str:
        return self.stdout.getvalue() + self.stderr.getvalue()


@dataclass
class _CaptureState:
    captured: CapturedIO
    tee: bool


_capture_state: ContextVar[_CaptureState | None] = ContextVar(
    "fast_domain_invoke_capture_state",
    default=None,
)
_proxy_lock = threading.RLock()
_stdout_proxy: "_CaptureProxy | None" = None
_stderr_proxy: "_CaptureProxy | None" = None


def _write_with_fallback(original, data: str) -> None:
    try:
        original.write(data)
    except UnicodeEncodeError as exc:
        encoding = getattr(original, "encoding", None) or exc.encoding or "ascii"
        safe_data = data.encode(
            encoding,
            errors="backslashreplace",
        ).decode(
            encoding,
            errors="replace",
        )
        original.write(safe_data)


class _Tee:
    """Stream wrapper that writes to both the original stream and a buffer."""

    def __init__(self, original, buffer: io.StringIO):
        self.original = original
        self.buffer = buffer

    def write(self, data):
        self.buffer.write(data)
        _write_with_fallback(self.original, data)
        return len(data)

    def flush(self):
        self.original.flush()
        self.buffer.flush()

    def isatty(self) -> bool:
        isatty = getattr(self.original, "isatty", None)
        return bool(isatty and isatty())

    def fileno(self) -> int:
        return self.original.fileno()


class _CaptureProxy:
    """Process-global stream proxy with context-local capture buffers."""

    def __init__(self, stream_name: Literal["stdout", "stderr"], original: TextIO):
        self.stream_name = stream_name
        self.original = original

    def set_original(self, original: TextIO) -> None:
        self.original = original

    def _buffer_for(self, state: _CaptureState) -> io.StringIO:
        if self.stream_name == "stdout":
            return state.captured.stdout
        return state.captured.stderr

    def write(self, data):
        state = _capture_state.get()

        if state is None:
            _write_with_fallback(self.original, data)
            return len(data)

        buffer = self._buffer_for(state)
        buffer.write(data)

        if state.tee:
            _write_with_fallback(self.original, data)

        return len(data)

    def flush(self):
        state = _capture_state.get()

        if state is None:
            self.original.flush()
            return

        buffer = self._buffer_for(state)
        if state.tee:
            self.original.flush()
        buffer.flush()

    def isatty(self) -> bool:
        state = _capture_state.get()
        if state is not None and not state.tee:
            return False

        isatty = getattr(self.original, "isatty", None)
        return bool(isatty and isatty())

    def fileno(self) -> int:
        state = _capture_state.get()
        if state is not None and not state.tee:
            return self._buffer_for(state).fileno()

        return self.original.fileno()


def _install_capture_proxies() -> None:
    global _stderr_proxy, _stdout_proxy

    with _proxy_lock:
        if isinstance(sys.stdout, _CaptureProxy):
            _stdout_proxy = sys.stdout
        else:
            if _stdout_proxy is None:
                _stdout_proxy = _CaptureProxy("stdout", sys.stdout)
            else:
                _stdout_proxy.set_original(sys.stdout)
            sys.stdout = _stdout_proxy

        if isinstance(sys.stderr, _CaptureProxy):
            _stderr_proxy = sys.stderr
        else:
            if _stderr_proxy is None:
                _stderr_proxy = _CaptureProxy("stderr", sys.stderr)
            else:
                _stderr_proxy.set_original(sys.stderr)
            sys.stderr = _stderr_proxy


@contextmanager
def capture_io(*, tee: bool = False) -> Generator[CapturedIO, None, None]:
    """Context manager to capture stdout and stderr.

    Args:
        tee: If True, output is written to both the original stream and the
             capture buffer (CLI mode). If False, output goes only to the
             capture buffer (API mode).

    Yields:
        CapturedIO: Object holding captured stdout/stderr StringIO buffers.
    """
    stdout_buffer = io.StringIO()
    stderr_buffer = io.StringIO()
    captured = CapturedIO(stdout=stdout_buffer, stderr=stderr_buffer)

    _install_capture_proxies()
    token = _capture_state.set(_CaptureState(captured=captured, tee=tee))

    try:
        yield captured
    finally:
        _capture_state.reset(token)
