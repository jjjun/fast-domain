"""Unit tests for invoke IO capture helpers."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from fast_domain.invoke.io_capture import _Tee, capture_io


class _OriginalStream:
    def __init__(self, *, is_tty: bool, fileno_value: int = 10):
        self._is_tty = is_tty
        self._fileno_value = fileno_value
        self.writes: list[str] = []
        self.flush_count = 0

    def write(self, data: str) -> None:
        self.writes.append(data)

    def flush(self) -> None:
        self.flush_count += 1

    def isatty(self) -> bool:
        return self._is_tty

    def fileno(self) -> int:
        return self._fileno_value


class _EncodingLimitedStream(_OriginalStream):
    encoding = "cp932"

    def write(self, data: str) -> None:
        data.encode(self.encoding)
        self.writes.append(data)


def test_tee_writes_to_original_and_buffer():
    original = _OriginalStream(is_tty=True)
    buffer = io.StringIO()
    tee = _Tee(original, buffer)

    tee.write("hello")
    tee.flush()

    assert original.writes == ["hello"]
    assert original.flush_count == 1
    assert buffer.getvalue() == "hello"


def test_tee_escapes_unencodable_console_output_and_preserves_buffer():
    original = _EncodingLimitedStream(is_tty=True)
    buffer = io.StringIO()
    tee = _Tee(original, buffer)

    result = tee.write("detail: 龖")

    assert result == len("detail: 龖")
    assert original.writes == [r"detail: \u9f96"]
    assert buffer.getvalue() == "detail: 龖"


@pytest.mark.parametrize(
    ("is_tty", "expected"),
    [
        (True, True),
        (False, False),
    ],
)
def test_tee_isatty_delegates_to_original(is_tty, expected):
    tee = _Tee(_OriginalStream(is_tty=is_tty), io.StringIO())

    assert tee.isatty() is expected


def test_tee_isatty_returns_false_when_original_has_no_isatty():
    tee = _Tee(io.StringIO(), io.StringIO())

    assert tee.isatty() is False


def test_tee_fileno_delegates_to_original():
    tee = _Tee(_OriginalStream(is_tty=True, fileno_value=42), io.StringIO())

    assert tee.fileno() == 42


def test_capture_io_isolates_concurrent_thread_output():
    barrier = Barrier(2)

    def run_capture(marker: str) -> str:
        with capture_io() as captured:
            barrier.wait(timeout=5)
            for index in range(50):
                print(f"{marker}:{index}")
            return captured.get_combined()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(run_capture, "task-a")
        second = executor.submit(run_capture, "task-b")

    first_output = first.result(timeout=5)
    second_output = second.result(timeout=5)

    assert "task-a:0" in first_output
    assert "task-a:49" in first_output
    assert "task-b:" not in first_output
    assert "task-b:0" in second_output
    assert "task-b:49" in second_output
    assert "task-a:" not in second_output
