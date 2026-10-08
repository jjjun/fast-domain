"""IO capture utilities for invoke task execution."""

from __future__ import annotations

import io
import sys
import threading
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Generator, Literal, TextIO

from fast_domain.invoke.result_sanitization import (
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    MESSAGE_TRUNCATED_MARKER,
)
from fast_domain.redaction import redact_truncated_text

_TRUNCATION_BOUNDARY_WINDOW = 8192
_TRUNCATION_BOUNDARY_DELIMITERS = frozenset(",;}]'\"")


class BoundedCaptureWriter:
    """Text writer retaining the exact head and tail of bounded task output."""

    def __init__(self, max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS):
        self.max_chars = max(0, max_chars)
        marker_chars = min(len(MESSAGE_TRUNCATED_MARKER), self.max_chars)
        available_chars = self.max_chars - marker_chars
        self._head_chars = (available_chars + 1) // 2
        self._tail_chars = available_chars // 2
        self._initial = io.StringIO()
        self._head = ""
        self._tail: deque[str] = deque()
        self._tail_length = 0
        self._truncated = False
        self._tail_preceding_char: str | None = None
        self._last_input_char: str | None = None

    @property
    def truncated(self) -> bool:
        return self._truncated

    def write(self, data: str) -> int:
        if not isinstance(data, str):
            raise TypeError(f"string argument expected, got '{type(data).__name__}'")
        if not data:
            return 0

        if not self._truncated:
            retained = self._initial.tell()
            if retained + len(data) <= self.max_chars:
                self._initial.write(data)
                self._last_input_char = data[-1]
                return len(data)
            self._start_truncating(data)
        else:
            self._append_tail(data)
        self._last_input_char = data[-1]
        return len(data)

    def _start_truncating(self, data: str) -> None:
        initial = self._initial.getvalue()
        self._initial.close()
        self._truncated = True
        self._head = (initial + data[: self._head_chars])[: self._head_chars]
        if self._tail_chars:
            if len(data) >= self._tail_chars:
                preceding_char = (
                    data[-self._tail_chars - 1]
                    if len(data) > self._tail_chars
                    else self._last_input_char
                )
                self._append_tail(
                    data[-self._tail_chars :],
                    preceding_char=preceding_char,
                )
            else:
                initial_chars = self._tail_chars - len(data)
                tail_start = len(initial) - initial_chars
                preceding_char = initial[tail_start - 1] if tail_start > 0 else None
                self._append_tail(
                    initial[-initial_chars:] + data,
                    preceding_char=preceding_char,
                )

    def _append_tail(
        self,
        data: str,
        *,
        preceding_char: str | None = None,
    ) -> None:
        if self._tail_chars <= 0 or not data:
            return
        if len(data) >= self._tail_chars:
            if len(data) > self._tail_chars:
                self._tail_preceding_char = data[-self._tail_chars - 1]
            else:
                self._tail_preceding_char = preceding_char or self._last_input_char
            self._tail.clear()
            retained = data[-self._tail_chars :]
            self._tail.append(retained)
            self._tail_length = len(retained)
            return

        self._tail.append(data)
        self._tail_length += len(data)
        overflow = self._tail_length - self._tail_chars
        while overflow > 0:
            first = self._tail[0]
            if len(first) <= overflow:
                self._tail.popleft()
                self._tail_length -= len(first)
                overflow -= len(first)
                self._tail_preceding_char = first[-1]
            else:
                self._tail[0] = first[overflow:]
                self._tail_length -= overflow
                self._tail_preceding_char = first[overflow - 1]
                overflow = 0

    def getvalue(self) -> str:
        if not self._truncated:
            return self._initial.getvalue()
        marker = MESSAGE_TRUNCATED_MARKER[: self.max_chars]
        head = self._head
        if head and not head.endswith("\n"):
            line_search_start = max(0, len(head) - _TRUNCATION_BOUNDARY_WINDOW)
            last_line_break = head.rfind("\n", line_search_start)
            if last_line_break >= 0:
                head = head[: last_line_break + 1]
            else:
                cut = max(0, len(head) - _TRUNCATION_BOUNDARY_WINDOW)
                delimiter = max(
                    (head.rfind(char, 0, cut) for char in _TRUNCATION_BOUNDARY_DELIMITERS),
                    default=-1,
                )
                head = head[:delimiter] if delimiter >= 0 else ""

        tail = "".join(self._tail)
        if self._tail_preceding_char != "\n":
            first_line_break = tail.find("\n", 0, _TRUNCATION_BOUNDARY_WINDOW)
            if first_line_break >= 0:
                tail = tail[first_line_break + 1 :]
            else:
                drop = min(len(tail), _TRUNCATION_BOUNDARY_WINDOW)
                while drop < len(tail) and not _is_boundary_delimiter(tail[drop]):
                    drop += 1
                if drop < len(tail):
                    drop += 1
                tail = tail[drop:]

        safe_head = redact_truncated_text(head)
        safe_tail = redact_truncated_text(tail)
        if len(safe_head) + len(marker) + len(safe_tail) > self.max_chars:
            available_chars = self.max_chars - len(marker)
            head_chars = (available_chars + 1) // 2
            tail_chars = available_chars // 2
            safe_head = safe_head[:head_chars]
            safe_tail = safe_tail[-tail_chars:] if tail_chars else ""

        return safe_head + marker + safe_tail

    def flush(self) -> None:
        pass

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")


def _is_boundary_delimiter(char: str) -> bool:
    return char.isspace() or char in _TRUNCATION_BOUNDARY_DELIMITERS


@dataclass
class CapturedIO:
    """Captured stdout and stderr content."""
    stdout: BoundedCaptureWriter
    stderr: BoundedCaptureWriter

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

    def __init__(self, original, buffer):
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

    def _buffer_for(self, state: _CaptureState) -> BoundedCaptureWriter:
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
def capture_io(
    *,
    tee: bool = False,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> Generator[CapturedIO, None, None]:
    """Context manager to capture stdout and stderr.

    Args:
        tee: If True, output is written to both the original stream and the
             capture buffer (CLI mode). If False, output goes only to the
             capture buffer (API mode).

    Yields:
        CapturedIO: Object holding captured stdout/stderr StringIO buffers.
    """
    stdout_buffer = BoundedCaptureWriter(max_chars)
    stderr_buffer = BoundedCaptureWriter(max_chars)
    captured = CapturedIO(stdout=stdout_buffer, stderr=stderr_buffer)

    _install_capture_proxies()
    token = _capture_state.set(_CaptureState(captured=captured, tee=tee))

    try:
        yield captured
    finally:
        _capture_state.reset(token)
