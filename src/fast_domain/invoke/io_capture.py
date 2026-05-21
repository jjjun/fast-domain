"""IO capture utilities for invoke task execution."""

from __future__ import annotations

import io
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Generator


@dataclass
class CapturedIO:
    """Captured stdout and stderr content."""
    stdout: io.StringIO
    stderr: io.StringIO

    def get_combined(self) -> str:
        return self.stdout.getvalue() + self.stderr.getvalue()


class _Tee:
    """Stream wrapper that writes to both the original stream and a buffer."""

    def __init__(self, original, buffer: io.StringIO):
        self.original = original
        self.buffer = buffer

    def write(self, data):
        self.buffer.write(data)
        try:
            self.original.write(data)
        except UnicodeEncodeError as exc:
            encoding = (
                getattr(self.original, "encoding", None)
                or exc.encoding
                or "ascii"
            )
            safe_data = data.encode(
                encoding,
                errors="backslashreplace",
            ).decode(
                encoding,
                errors="replace",
            )
            self.original.write(safe_data)
        return len(data)

    def flush(self):
        self.original.flush()
        self.buffer.flush()

    def isatty(self) -> bool:
        isatty = getattr(self.original, "isatty", None)
        return bool(isatty and isatty())

    def fileno(self) -> int:
        return self.original.fileno()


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

    original_stdout = sys.stdout
    original_stderr = sys.stderr

    try:
        if tee:
            sys.stdout = _Tee(original_stdout, stdout_buffer)
            sys.stderr = _Tee(original_stderr, stderr_buffer)
        else:
            sys.stdout = stdout_buffer
            sys.stderr = stderr_buffer

        yield CapturedIO(stdout=stdout_buffer, stderr=stderr_buffer)
    finally:
        sys.stdout = original_stdout
        sys.stderr = original_stderr
