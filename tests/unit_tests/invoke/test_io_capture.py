"""Unit tests for invoke IO capture helpers."""

from __future__ import annotations

import io
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from fast_domain.invoke.io_capture import BoundedCaptureWriter, _Tee, capture_io
from fast_domain.invoke.result_sanitization import (
    sanitize_task_result,
    truncate_task_message,
)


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


@pytest.mark.parametrize(
    ("max_chars", "value"),
    [
        (64, "below limit"),
        (64, "x" * 64),
        (64, "head-" + ("x" * 100) + "-tail"),
        (8, "x" * 100),
        (0, "x"),
    ],
)
def test_bounded_capture_matches_task_message_truncation(max_chars, value):
    writer = BoundedCaptureWriter(max_chars)

    for offset in range(0, len(value), 7):
        writer.write(value[offset : offset + 7])

    assert writer.getvalue() == truncate_task_message(value, max_chars)
    assert writer.truncated is (len(value) > max_chars)


def test_bounded_capture_preserves_split_writes_and_return_lengths():
    writer = BoundedCaptureWriter(64)

    assert writer.write("head-secret") == len("head-secret")
    assert writer.write("-middle-" + ("x" * 100)) == len("-middle-" + ("x" * 100))
    assert writer.write("-tail-secret") == len("-tail-secret")

    assert writer.getvalue() == truncate_task_message(
        "head-secret-middle-" + ("x" * 100) + "-tail-secret",
        64,
    )


def test_bounded_capture_fileno_matches_stringio():
    writer = BoundedCaptureWriter(64)

    with pytest.raises(io.UnsupportedOperation):
        writer.fileno()


def test_capture_io_bounds_stdout_and_stderr_independently():
    with capture_io(max_chars=64) as captured:
        print("stdout-" + ("o" * 100) + "-tail")
        print("stderr-" + ("e" * 100) + "-tail", file=sys.stderr)

    assert captured.stdout.getvalue().startswith("stdout-")
    assert captured.stdout.getvalue().endswith("-tail\n")
    assert captured.stderr.getvalue().startswith("stderr-")
    assert captured.stderr.getvalue().endswith("-tail\n")
    assert len(captured.stdout.getvalue()) == 64
    assert len(captured.stderr.getvalue()) == 64


def test_sanitize_task_result_redacts_nested_strings_and_truncates():
    result = sanitize_task_result(
        {"token": "secret-token", "nested": {"password": "super-secret"}},
        max_chars=50,
    )

    assert result is not None
    assert result["_truncated"] is True
    assert "secret-token" not in result["json"]
    assert "super-secret" not in result["json"]
