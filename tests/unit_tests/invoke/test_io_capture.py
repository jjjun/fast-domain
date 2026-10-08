"""Unit tests for invoke IO capture helpers."""

from __future__ import annotations

import io
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

import pytest

from fast_domain.config import config
from fast_domain.invoke.io_capture import (
    _REDACTION_STATE_CARRY_CHARS,
    BoundedCaptureWriter,
    _Tee,
    capture_io,
)
from fast_domain.invoke.result_sanitization import (
    MESSAGE_TRUNCATED_MARKER,
    sanitize_task_message,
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
    assert writer._tail_length <= writer._tail_storage_chars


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
@pytest.mark.parametrize("write_style", ["single", "line"])
def test_bounded_capture_write_throughput_for_timestamp_and_dash_heavy_text(
    pattern,
    write_style,
):
    repeats = 5 * 1024 * 1024 // len(pattern)
    text = pattern * repeats
    throughput_mib = _best_bounded_capture_throughput(
        pattern,
        text,
        repeats,
        write_style,
    )

    print(f"{write_style} {pattern[:32]!r}: {throughput_mib:.1f} MiB/s")
    assert throughput_mib >= 20


@pytest.mark.run_benchmark
def test_bounded_capture_write_throughput_for_japanese_log_lines():
    pattern = (
        "2026-10-08 12:34:56 INFO 日本語ログ: リクエストの検証と処理が完了しました。"
        "処理件数=12345、所要時間=0.42秒\n"
    )
    repeats = 5 * 1024 * 1024 // len(pattern)
    text = pattern * repeats
    throughput_mib = _best_bounded_capture_throughput(
        pattern,
        text,
        repeats,
        "line",
    )

    print(f"line {pattern[:32]!r}: {throughput_mib:.1f} MiB/s")
    assert throughput_mib >= 20


def _best_bounded_capture_throughput(
    pattern: str,
    text: str,
    repeats: int,
    write_style: str,
) -> float:
    throughputs = []
    line = pattern.removesuffix("\n")
    written_chars = (
        len(text)
        if write_style == "single"
        else repeats * (len(line) + 1)
    )

    for _ in range(3):
        writer = BoundedCaptureWriter()
        started = perf_counter()
        if write_style == "single":
            writer.write(text)
        else:
            for _ in range(repeats):
                writer.write(line)
                writer.write("\n")
        writer.getvalue()
        elapsed = perf_counter() - started
        throughputs.append(written_chars / elapsed / (1024 * 1024))

    return max(throughputs)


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


def _long_quoted_value_with_tail_inside(key: str, sentinel: str) -> str:
    """Return output whose retained tail starts inside a long quoted value for ``key``."""
    tail_chars = BoundedCaptureWriter()._tail_chars
    prefix = "y" * 200_000 + "\n"
    assignment = f'{key}="'
    construct = assignment + "k" * 9000 + " " + sentinel + ' end"\n'
    tail_start = len(prefix) + len(assignment) + 500
    suffix_chars = tail_start + tail_chars - len(prefix) - len(construct)
    return prefix + construct + ("z\n" * suffix_chars)[:suffix_chars]


@pytest.mark.parametrize(
    ("key", "sensitive"),
    [
        ("password", True),
        ("passwd", True),
        ("pwd", True),
        ("token", True),
        ("secret", True),
        ("apikey", True),
        ("api_key", True),
        ("API-KEY", True),
        ("x-api-key", True),
        ("X-Auth-Token", True),
        ("access_token", True),
        ("pa\u017f\u017fword", True),
        ("ap\u0131key", True),
        ("to\u212aen", True),
        ("\u017fecret", True),
        ("PASSWORD", True),
        ("input_tokens", False),
        ("monkey", False),
        ("diagnostic", False),
    ],
)
def test_bounded_capture_tracker_and_text_masking_agree_on_default_keys(key, sensitive):
    sentinel = "keyparity-secret-sentinel"
    text = _long_quoted_value_with_tail_inside(key, sentinel)

    hidden_by_text_masking = sentinel not in sanitize_task_message(text)
    writer = BoundedCaptureWriter()
    writer.write(text)

    assert hidden_by_text_masking is sensitive
    if hidden_by_text_masking:
        # A plain bool keeps pytest from diffing the large captured text on failure.
        leaked = sentinel in sanitize_task_message(writer.getvalue())
        assert not leaked
    else:
        assert sentinel in sanitize_task_message(writer.getvalue())


@pytest.mark.parametrize(("key", "sensitive"), [("session_id", True), ("password", False)])
def test_bounded_capture_tracker_and_text_masking_agree_on_custom_keys(
    monkeypatch, key, sensitive
):
    monkeypatch.setattr(config.errorlog, "secret_key_pattern", r"session[_-]?id")
    sentinel = "custom-keyparity-secret-sentinel"
    text = _long_quoted_value_with_tail_inside(key, sentinel)

    hidden_by_text_masking = sentinel not in sanitize_task_message(text)
    writer = BoundedCaptureWriter()
    writer.write(text)

    assert hidden_by_text_masking is sensitive
    if hidden_by_text_masking:
        # A plain bool keeps pytest from diffing the large captured text on failure.
        leaked = sentinel in sanitize_task_message(writer.getvalue())
        assert not leaked
    else:
        assert sentinel in sanitize_task_message(writer.getvalue())


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize(
    ("key", "prior_assignments", "secret_key_pattern"),
    [
        ("session_id", 'session_id="first" session_id="second" ', r"session[_-]?id"),
        ("pa\u017f\u017fword", "", None),
    ],
)
def test_bounded_capture_redacts_issue507_carry_boundary_values(
    monkeypatch,
    chunked,
    key,
    prior_assignments,
    secret_key_pattern,
):
    if secret_key_pattern is not None:
        monkeypatch.setattr(config.errorlog, "secret_key_pattern", secret_key_pattern)

    sentinel = "ISSUE507_SYNTHETIC_SECRET_SENTINEL"
    writer = BoundedCaptureWriter()
    construct = f'{key}="' + (" " * 9000) + sentinel + '"'
    text = (
        ("p" * 70_000)
        + prior_assignments
        + construct
        + ("s" * (writer._tail_chars + _REDACTION_STATE_CARRY_CHARS + 1 - len(construct)))
    )

    assert sentinel not in sanitize_task_message(text)
    if chunked:
        for offset in range(0, len(text), 701):
            writer.write(text[offset : offset + 701])
    else:
        writer.write(text)

    assert sentinel not in sanitize_task_message(writer.getvalue())


def test_bounded_capture_redacts_openers_at_tail_and_carry_boundaries():
    writer_limit = 1024
    probe = BoundedCaptureWriter(writer_limit)
    tail_chars = probe._tail_chars
    sentinel = "ISSUE505_FAST_BOUNDARY_SENTINEL"
    long_key = "x-" + ("a" * 300) + "-key"
    cases = [
        ("quoted", 'password="', " padding " + sentinel + ' end"'),
        (
            "multiline_quote",
            'password="',
            "first line\nsecond line " + sentinel + ' end"',
        ),
        ("json_quote", '{"api_key": "', " padding " + sentinel + ' end"}'),
        ("long_key", long_key + '= "', " padding " + sentinel + ' end"'),
        ("sql", "[SQL:", " value " + sentinel + "]\n"),
        ("parameters", "[parameters:", " value " + sentinel + "')]\n"),
        (
            "pem",
            "-----BEGIN PRIVATE KEY-----",
            "\n" + sentinel + "\n-----END PRIVATE KEY-----",
        ),
    ]

    for case_name, opening, payload in cases:
        construct = opening + payload
        assert sentinel not in sanitize_task_message(construct)
        boundary_offsets = list(range(len(opening) + 1))
        boundary_offsets.extend((len(opening) + 3, len(opening) + 8))

        for boundary_side in ("tail", "carry"):
            carry_offset = (
                _REDACTION_STATE_CARRY_CHARS if boundary_side == "carry" else 0
            )
            prefix_chars = writer_limit + 200
            for boundary_offset in boundary_offsets:
                padding_chars = (
                    tail_chars
                    + carry_offset
                    + boundary_offset
                    - len(construct)
                )
                assert padding_chars >= 0, (case_name, boundary_side)
                text = (
                    ("p" * (prefix_chars - 1))
                    + "\n"
                    + construct
                    + ("s" * padding_chars)
                )
                writer = BoundedCaptureWriter(writer_limit)
                writer.write(text)

                assert sentinel not in sanitize_task_message(writer.getvalue()), (
                    f"{boundary_side} boundary leaked {case_name} at "
                    f"offset {boundary_offset}"
                )


@pytest.mark.run_benchmark
@pytest.mark.parametrize("boundary_side", ["head", "tail", "carry"])
@pytest.mark.parametrize("chunked", [False, True])
def test_bounded_capture_redacts_openers_across_truncation_boundaries(
    boundary_side,
    chunked,
):
    writer_limit = 18_500
    writer = BoundedCaptureWriter(writer_limit)
    head_chars = writer._head_chars
    tail_chars = writer._tail_chars
    sentinel = "ISSUE505_BOUNDARY_SECRET_SENTINEL"
    rng = random.Random(505)
    cases = [
        (
            "quoted_long_ws",
            'password="',
            lambda fill_chars: 'password="'
            + (" ,;}]'\t" * (fill_chars // 7))
            + sentinel
            + '"',
        ),
        (
            "quoted_multiline",
            'password="',
            lambda fill_chars: 'password="line one\n'
            + ("x" * fill_chars)
            + "\n"
            + sentinel
            + '"',
        ),
        (
            "json_quoted_ws",
            '{"api_key": "',
            lambda fill_chars: '{"api_key": "'
            + (" " * fill_chars)
            + sentinel
            + '"}',
        ),
        (
            "long_extended_key",
            "x-" + ("a" * 300) + "-key=\"",
            lambda fill_chars: "x-"
            + ("a" * 300)
            + "-key=\""
            + ("x" * fill_chars)
            + sentinel
            + '"',
        ),
        (
            "sql_long",
            "[SQL:",
            lambda fill_chars: "[SQL: "
            + ("x" * fill_chars)
            + sentinel
            + "]\n",
        ),
        (
            "sql_params_long",
            "[parameters:",
            lambda fill_chars: "[parameters: ("
            + ("x" * fill_chars)
            + sentinel
            + "')]\n",
        ),
        (
            "pem_long",
            "-----BEGIN PRIVATE KEY-----",
            lambda fill_chars: "-----BEGIN PRIVATE KEY-----\n"
            + ("pem-data\n" * (fill_chars // 9))
            + sentinel
            + "\n-----END PRIVATE KEY-----",
        ),
    ]

    for case_name, opening, make_construct in cases:
        fill_chars = 8800 if case_name == "long_extended_key" else 9000
        construct = make_construct(fill_chars)
        boundary_offsets = list(range(len(opening) + 1))
        boundary_offsets.extend((len(opening) + 3, len(opening) + 16))

        for boundary_offset in boundary_offsets:
            if boundary_side in {"tail", "carry"}:
                prefix_chars = writer_limit - tail_chars + 100
                carry_offset = (
                    _REDACTION_STATE_CARRY_CHARS
                    if boundary_side == "carry"
                    else 0
                )
                boundary = prefix_chars + boundary_offset + carry_offset
                prefix = ("p" * (prefix_chars - 1)) + "\n"
                total_chars = boundary + tail_chars
            else:
                prefix = "p" * (head_chars - boundary_offset)
                tail_start = head_chars + 8_000
                total_chars = tail_start + tail_chars

            suffix_chars = total_chars - len(prefix) - len(construct)
            assert suffix_chars >= 0
            text = prefix + construct + ("s" * suffix_chars)
            assert len(text) == total_chars
            assert sentinel not in sanitize_task_message(text)

            writer = BoundedCaptureWriter(writer_limit)
            if chunked:
                offset = 0
                while offset < len(text):
                    chunk_end = min(len(text), offset + rng.randint(1, 7_000))
                    writer.write(text[offset:chunk_end])
                    offset = chunk_end
            else:
                writer.write(text)

            assert writer.truncated
            captured = sanitize_task_message(writer.getvalue())
            assert sentinel not in captured, (
                f"{boundary_side} boundary leaked {case_name} at "
                f"offset {boundary_offset} (chunked={chunked})"
            )


@pytest.mark.run_benchmark
@pytest.mark.parametrize("boundary_side", ["head", "tail", "carry"])
@pytest.mark.parametrize("chunked", [False, True])
def test_bounded_capture_redacts_repeated_custom_openers_across_boundaries(
    monkeypatch,
    boundary_side,
    chunked,
):
    monkeypatch.setattr(config.errorlog, "secret_key_pattern", r"session[_-]?id")
    writer_limit = 18_500
    probe = BoundedCaptureWriter(writer_limit)
    head_chars = probe._head_chars
    tail_chars = probe._tail_chars
    prior_assignments = 'session_id="first" session_id="second" '
    opening = 'session_id="'
    sentinel = "ISSUE507_CUSTOM_BOUNDARY_SECRET_SENTINEL"
    value = ("x" * 9000) + sentinel + '"'
    construct = prior_assignments + opening + value
    boundary_offsets = list(range(len(opening) + 1))
    boundary_offsets.extend((len(opening) + 3, len(opening) + 16))
    rng = random.Random(507)

    for boundary_offset in boundary_offsets:
        if boundary_side in {"tail", "carry"}:
            prefix_chars = writer_limit - tail_chars + 100
            carry_offset = (
                _REDACTION_STATE_CARRY_CHARS
                if boundary_side == "carry"
                else 0
            )
            boundary = prefix_chars + len(prior_assignments) + boundary_offset + carry_offset
            prefix = ("p" * (prefix_chars - 1)) + "\n"
            total_chars = boundary + tail_chars
        else:
            prefix_chars = head_chars - len(prior_assignments) - boundary_offset
            prefix = "p" * prefix_chars
            tail_start = head_chars + 8000
            total_chars = tail_start + tail_chars

        suffix_chars = total_chars - len(prefix) - len(construct)
        assert suffix_chars >= 0
        text = prefix + construct + ("s" * suffix_chars)
        assert sentinel not in sanitize_task_message(text)

        writer = BoundedCaptureWriter(writer_limit)
        if chunked:
            offset = 0
            while offset < len(text):
                chunk_end = min(len(text), offset + rng.randint(1, 7000))
                writer.write(text[offset:chunk_end])
                offset = chunk_end
        else:
            writer.write(text)

        assert writer.truncated
        captured = sanitize_task_message(writer.getvalue())
        assert sentinel not in captured, (
            f"{boundary_side} boundary leaked repeated custom assignment at "
            f"offset {boundary_offset} (chunked={chunked})"
        )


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
