"""Unit tests for invoke IO capture helpers."""

from __future__ import annotations

import io
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

import pytest

from fast_domain.config import config
from fast_domain.invoke.io_capture import BoundedCaptureWriter, _Tee, capture_io
from fast_domain.invoke.result_sanitization import (
    MESSAGE_TRUNCATED_MARKER,
    sanitize_task_result,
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
def test_bounded_capture_preserves_untruncated_text_and_marks_truncation(
    max_chars,
    value,
):
    writer = BoundedCaptureWriter(max_chars)

    for offset in range(0, len(value), 7):
        writer.write(value[offset : offset + 7])

    if len(value) <= max_chars:
        assert writer.getvalue() == value
    else:
        assert len(writer.getvalue()) <= max_chars
        assert MESSAGE_TRUNCATED_MARKER[:max_chars] in writer.getvalue()
    assert writer.truncated is (len(value) > max_chars)


def test_bounded_capture_preserves_split_writes_and_return_lengths():
    writer = BoundedCaptureWriter(64)
    middle = "middle-" + ("x" * 100)
    tail = "-tail-secret\n"

    assert writer.write("head-secret\n") == len("head-secret\n")
    assert writer.write(middle) == len(middle)
    assert writer.write("\n" + tail) == len("\n" + tail)

    assert writer.getvalue() == (
        "head-secret\n" + MESSAGE_TRUNCATED_MARKER + tail
    )


def test_bounded_capture_discards_secret_at_head_line_cut():
    writer = BoundedCaptureWriter(256)
    sentinel = "HEAD_BOUNDARY_SECRET_SENTINEL"
    text = "safe-line\n" + ("x" * 75) + "password=" + sentinel + "\n"
    text += "padding\n" * 80

    writer.write(text)
    captured = writer.getvalue()

    assert captured.startswith("safe-line\n")
    assert "HEAD_BOUNDARY_SECRET" not in captured


def test_bounded_capture_discards_secret_when_key_and_value_are_split_writes():
    writer = BoundedCaptureWriter(128)
    sentinel = "SPLIT_WRITE_SECRET_SENTINEL"
    tail_chars = (128 - len(MESSAGE_TRUNCATED_MARKER)) // 2
    padding = tail_chars - len(sentinel)

    writer.write("prefix\n" + ("x" * 70000) + "pass")
    writer.write("word=" + sentinel + ("p" * padding))
    captured = writer.getvalue()

    assert captured == "prefix\n" + MESSAGE_TRUNCATED_MARKER
    assert sentinel not in captured


@pytest.mark.parametrize(
    ("boundary", "complete"),
    [
        ("head", True),
        ("head", False),
        ("tail", True),
        ("tail", False),
    ],
)
def test_bounded_capture_redacts_pem_material_at_truncation_boundaries(
    boundary,
    complete,
):
    writer = BoundedCaptureWriter(256)
    begin = "-----BEGIN PRIVATE KEY-----\n"
    end = "-----END PRIVATE KEY-----\n"

    if boundary == "head":
        sentinel = "HEAD_PEM_SECRET_SENTINEL"
        pem = begin + (sentinel + "\n") * 8
        if complete:
            pem += end
        text = "safe-line\n" + pem + ("gap\n" * 80)
    else:
        sentinel = "TAIL_PEM_SECRET_SENTINEL"
        pem = begin + (sentinel + "\n") * (8 if complete else 3)
        if complete:
            pem += end
        text = ("prefix\n" * 80) + pem

    writer.write(text)
    captured = writer.getvalue()

    assert sentinel not in captured


def test_bounded_capture_discards_a_single_long_line():
    writer = BoundedCaptureWriter(128)

    writer.write("x" * 1000)

    assert writer.getvalue() == MESSAGE_TRUNCATED_MARKER
    assert len(writer.getvalue()) <= 128
    assert len(writer._head) <= writer._head_chars
    assert writer._tail_length <= writer._tail_chars


def test_bounded_capture_keeps_substantial_head_and_tail_of_single_line_json():
    writer = BoundedCaptureWriter()
    text = "[" + ",".join("0" for _ in range(138895)) + "]"
    assert len(text) == 277791

    writer.write(text)
    captured = writer.getvalue()

    assert MESSAGE_TRUNCATED_MARKER in captured
    assert captured.startswith("[0,0,")
    assert captured.endswith(",0,0]")
    assert len(captured) > 40000


@pytest.mark.run_benchmark
@pytest.mark.parametrize(
    "pattern",
    [
        "2026-10-08 12:34:56 INFO request completed\n",
        "| 2026-10-08 12:34:56 | INFO | request completed |\n",
        "2026-10-08 ------------------------------\n",
        "-" * 128,
    ],
)
def test_bounded_capture_write_throughput_for_timestamp_and_dash_heavy_text(
    pattern,
):
    text = pattern * (5 * 1024 * 1024 // len(pattern))
    writer = BoundedCaptureWriter()

    started = perf_counter()
    writer.write(text)
    writer.getvalue()
    elapsed = perf_counter() - started

    assert len(text) / elapsed >= 20 * 1024 * 1024


def test_bounded_capture_keeps_redacted_output_within_the_configured_cap():
    writer = BoundedCaptureWriter(64)
    text = "secret=x\n" * 20

    writer.write(text)
    captured = writer.getvalue()

    assert len(captured) <= 64
    assert "secret=x" not in captured
    assert MESSAGE_TRUNCATED_MARKER in captured


def test_bounded_capture_applies_custom_patterns_to_retained_segments(monkeypatch):
    monkeypatch.setattr(
        config.errorlog,
        "redact_patterns",
        [r"custom-secret-[A-Z]+"],
    )
    writer = BoundedCaptureWriter(256)
    text = "start\n" + ("filler\n" * 60)
    text += "custom-secret-SENTINEL\n" + ("tail\n" * 8)

    writer.write(text)
    captured = writer.getvalue()

    assert "[REDACTED]" in captured
    assert "custom-secret-SENTINEL" not in captured


def test_bounded_capture_fileno_matches_stringio():
    writer = BoundedCaptureWriter(64)

    with pytest.raises(io.UnsupportedOperation):
        writer.fileno()


def test_capture_io_bounds_stdout_and_stderr_independently():
    with capture_io(max_chars=64) as captured:
        print("stdout-start\n" + ("o" * 100) + "\nstdout-tail\n", end="")
        print(
            "stderr-start\n" + ("e" * 100) + "\nstderr-tail\n",
            file=sys.stderr,
            end="",
        )

    assert captured.stdout.getvalue().startswith("stdout-start\n")
    assert captured.stdout.getvalue().endswith("stdout-tail\n")
    assert captured.stderr.getvalue().startswith("stderr-start\n")
    assert captured.stderr.getvalue().endswith("stderr-tail\n")
    assert len(captured.stdout.getvalue()) <= 64
    assert len(captured.stderr.getvalue()) <= 64


def test_capture_io_redacts_combined_truncated_stdout_and_stderr():
    stdout_sentinel = "STDOUT_SECRET_SENTINEL"
    stderr_sentinel = "STDERR_SECRET_SENTINEL"
    tail_chars = (128 - len(MESSAGE_TRUNCATED_MARKER)) // 2
    padding = tail_chars - len(stdout_sentinel)

    with capture_io(max_chars=128) as captured:
        stdout = "stdout-prefix\n" + ("x" * 200) + "password="
        stderr = "stderr-prefix\n" + ("y" * 200) + "token="
        print(stdout + stdout_sentinel + ("p" * padding), end="")
        print(
            stderr + stderr_sentinel + ("q" * padding),
            file=sys.stderr,
            end="",
        )

    combined = captured.get_combined()

    assert stdout_sentinel not in combined
    assert stderr_sentinel not in combined


def test_sanitize_task_result_redacts_nested_strings_and_truncates():
    result = sanitize_task_result(
        {"token": "secret-token", "nested": {"password": "super-secret"}},
        max_chars=50,
    )

    assert result is not None
    assert result["_truncated"] is True
    assert "secret-token" not in result["json"]
    assert "super-secret" not in result["json"]
