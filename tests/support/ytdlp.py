"""Stand-ins for `subprocess.Popen` used by the yt-dlp client tests."""

from __future__ import annotations

import subprocess

from fast_domain.ytdlp import ProxySpec, YtdlpClient, YtdlpSettings


def make_client(
    settings: YtdlpSettings | None = None,
    *,
    proxy: ProxySpec | None = None,
    subprocess_env: dict[str, str] | None = None,
) -> YtdlpClient:
    """Build a client from explicit settings; no global config is consulted."""
    return YtdlpClient(
        settings or YtdlpSettings(),
        proxy=proxy,
        subprocess_env=subprocess_env or {},
    )


class FakeStream:
    """Iterable stand-in for a `Popen` pipe, closable like the real thing."""

    def __init__(self, lines):
        self._iter = iter(lines)
        self._remainder = ""
        self.closed = False

    def __iter__(self):
        return self._iter

    def readline(self, size=-1):
        line = self._remainder
        if not line:
            try:
                line = next(self._iter)
            except StopIteration:
                return ""
        self._remainder = ""
        if size >= 0 and len(line) > size:
            self._remainder = line[size:]
            return line[:size]
        return line

    def close(self):
        self.closed = True


class FakePopen:
    """Stand-in for `subprocess.Popen`, feeding fixed stdout/stderr lines."""

    def __init__(self, *, stdout_lines=(), stderr_lines=(), returncode: int = 0):
        self.pid = None
        self.stdout = FakeStream(stdout_lines)
        self.stderr = FakeStream(stderr_lines)
        self._returncode = returncode
        self.killed = False
        self._waited = False

    def poll(self):
        return self._returncode if self._waited else None

    def wait(self, timeout=None):
        self._waited = True
        return self._returncode

    def kill(self):
        self.killed = True


class TimeoutThenExitPopen(FakePopen):
    """FakePopen whose first `wait()` call times out; the post-kill wait exits."""

    def __init__(self, *, stdout_lines=(), stderr_lines=(), returncode: int = 0):
        super().__init__(
            stdout_lines=stdout_lines, stderr_lines=stderr_lines, returncode=returncode
        )
        self._wait_calls = 0

    def wait(self, timeout=None):
        self._wait_calls += 1
        if self._wait_calls == 1:
            raise subprocess.TimeoutExpired(cmd="yt-dlp", timeout=timeout)
        self._waited = True
        return self._returncode


class BoomStream:
    """Iterable stream that raises after yielding a fixed number of lines,
    simulating a broken pipe read partway through `yt-dlp`'s output."""

    def __init__(self, lines, *, boom_after, exc):
        self._lines = list(lines)
        self._boom_after = boom_after
        self._exc = exc
        self.closed = False
        self._line_iterator = iter(self)

    def __iter__(self):
        for index, line in enumerate(self._lines):
            if index == self._boom_after:
                raise self._exc
            yield line

    def readline(self, size=-1):
        try:
            line = next(self._line_iterator)
        except StopIteration:
            return ""
        return line if size < 0 else line[:size]

    def close(self):
        self.closed = True
