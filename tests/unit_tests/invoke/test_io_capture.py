"""Unit tests for invoke IO capture helpers."""

from __future__ import annotations

import io
import random
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

import pytest

from fast_domain.config import config
from fast_domain.invoke.io_capture import (
    _REDACTION_STATE_CARRY_CHARS,
    BoundedCaptureWriter,
    _CaptureProxy,
    _DroppedPrefixRedactionTracker,
    _find_unescaped_quote,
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


class _StreamWithoutIsatty:
    def write(self, data: str) -> None:
        pass

    def flush(self) -> None:
        pass


def test_capture_proxy_tee_writes_to_original_and_buffer():
    original = _OriginalStream(is_tty=True)
    proxy = _CaptureProxy("stdout", original)

    with capture_io(tee=True) as captured:
        proxy.write("hello")
        proxy.flush()

    assert original.writes == ["hello"]
    assert original.flush_count == 1
    assert captured.stdout.getvalue() == "hello"


def test_capture_proxy_tee_escapes_unencodable_console_output_and_preserves_buffer():
    original = _EncodingLimitedStream(is_tty=True)
    proxy = _CaptureProxy("stdout", original)

    with capture_io(tee=True) as captured:
        result = proxy.write("detail: 龖")

    assert result == len("detail: 龖")
    assert original.writes == [r"detail: \u9f96"]
    assert captured.stdout.getvalue() == "detail: 龖"


@pytest.mark.parametrize(
    ("is_tty", "expected"),
    [
        (True, True),
        (False, False),
    ],
)
def test_capture_proxy_tee_isatty_delegates_to_original(is_tty, expected):
    proxy = _CaptureProxy("stdout", _OriginalStream(is_tty=is_tty))

    with capture_io(tee=True):
        assert proxy.isatty() is expected


def test_capture_proxy_isatty_returns_false_when_original_has_no_isatty():
    proxy = _CaptureProxy("stdout", _StreamWithoutIsatty())

    with capture_io(tee=True):
        assert proxy.isatty() is False


def test_capture_proxy_tee_fileno_delegates_to_original():
    proxy = _CaptureProxy("stdout", _OriginalStream(is_tty=True, fileno_value=42))

    with capture_io(tee=True):
        assert proxy.fileno() == 42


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


_TIMESTAMP_AND_DASH_PATTERNS = [
    "2026-10-08 12:34:56 INFO request completed\n",
    "| 2026-10-08 12:34:56 | INFO | request completed |\n",
    "2026-10-08 ------------------------------\n",
    "-" * 128,
]
_JAPANESE_LOG_LINE = (
    "2026-10-08 12:34:56 INFO 日本語ログ: リクエストの検証と処理が完了しました。"
    "処理件数=12345、所要時間=0.42秒\n"
)
# Line-style capture is checked against _ReferenceCaptureWriter measured back to back in
# the same run, using the median of the per-round ratios, so machine load cancels out.
# On the Windows dev machine the median ratio is about 0.45 for ASCII log lines, 0.34 for
# Japanese lines, and 0.27 for all-dash lines, which scan for PEM markers at every
# position; it stayed there while absolute throughput dropped by half under load. The
# 5-30x slowdowns these benchmarks exist to catch (fast-domain#501, #505) push it far
# below these floors.
_MIN_LINE_THROUGHPUT_RATIO = 0.2
_MIN_ALL_DASH_LINE_THROUGHPUT_RATIO = 0.12


@pytest.mark.run_benchmark
@pytest.mark.parametrize("pattern", _TIMESTAMP_AND_DASH_PATTERNS)
def test_bounded_capture_single_write_throughput_for_timestamp_and_dash_heavy_text(
    pattern,
):
    repeats = 5 * 1024 * 1024 // len(pattern)
    text = pattern * repeats
    throughputs = []
    for _ in range(3):
        writer = BoundedCaptureWriter()
        started = perf_counter()
        writer.write(text)
        writer.getvalue()
        throughputs.append(len(text) / (perf_counter() - started) / (1024 * 1024))
    throughput_mib = max(throughputs)

    print(f"single {pattern[:32]!r}: {throughput_mib:.1f} MiB/s")
    # A single large write runs at about 60 MiB/s, so this absolute floor has a wide margin.
    assert throughput_mib >= 20


@pytest.mark.run_benchmark
@pytest.mark.parametrize(
    ("pattern", "min_ratio"),
    [
        *[(pattern, _MIN_LINE_THROUGHPUT_RATIO) for pattern in _TIMESTAMP_AND_DASH_PATTERNS[:3]],
        (_TIMESTAMP_AND_DASH_PATTERNS[3], _MIN_ALL_DASH_LINE_THROUGHPUT_RATIO),
        (_JAPANESE_LOG_LINE, _MIN_LINE_THROUGHPUT_RATIO),
    ],
)
def test_bounded_capture_line_write_throughput_relative_to_reference(pattern, min_ratio):
    ratio, capture_mib, reference_mib = _line_throughput_ratio(BoundedCaptureWriter, pattern)

    print(
        f"line {ascii(pattern[:32])}: median ratio {ratio:.2f} "
        f"(best {capture_mib:.1f} vs reference {reference_mib:.1f} MiB/s)"
    )
    assert ratio >= min_ratio


@pytest.mark.run_benchmark
def test_line_throughput_ratio_check_detects_a_slowed_capture_writer():
    ratio, _, _ = _line_throughput_ratio(_SlowedCaptureWriter, _TIMESTAMP_AND_DASH_PATTERNS[0])

    print(f"slowed writer median ratio {ratio:.2f}")
    assert ratio < _MIN_LINE_THROUGHPUT_RATIO


class _ReferenceCaptureWriter:
    """Head and tail retention without redaction tracking: the cost of capture itself."""

    def __init__(self) -> None:
        sizes = BoundedCaptureWriter()
        self._head_chars = sizes._head_chars
        self._tail_chars = sizes._tail_chars
        self._head = io.StringIO()
        self._head_length = 0
        self._tail: deque[str] = deque()
        self._tail_length = 0

    def write(self, data: str) -> int:
        written = len(data)
        if self._head_length < self._head_chars:
            taken = data[: self._head_chars - self._head_length]
            self._head.write(taken)
            self._head_length += len(taken)
            data = data[len(taken) :]
        if data:
            self._tail.append(data)
            self._tail_length += len(data)
            while self._tail_length - len(self._tail[0]) >= self._tail_chars:
                self._tail_length -= len(self._tail.popleft())
        return written

    def getvalue(self) -> str:
        return self._head.getvalue() + "".join(self._tail)[-self._tail_chars :]


class _SlowedCaptureWriter(BoundedCaptureWriter):
    """Per-write lowercasing and marker search, like the #505 regression this guards."""

    _carry = "x" * 512

    def write(self, data: str) -> int:
        for _ in range(8):
            (self._carry + data).lower().find("password")
        return super().write(data)


def _line_throughput_ratio(writer_factory, pattern: str) -> tuple[float, float, float]:
    """Return the median per-round line-style throughput ratio against the reference.

    Each round measures the reference and then writer_factory back to back, so both see
    the same machine load. The best throughputs are returned too, for reporting.
    """
    line = pattern.removesuffix("\n")
    repeats = 5 * 1024 * 1024 // (len(line) + 1)
    written_chars = repeats * (len(line) + 1)

    def measure(factory) -> float:
        writer = factory()
        started = perf_counter()
        for _ in range(repeats):
            writer.write(line)
            writer.write("\n")
        writer.getvalue()
        return written_chars / (perf_counter() - started) / (1024 * 1024)

    capture, reference = [], []
    for _ in range(5):
        reference.append(measure(_ReferenceCaptureWriter))
        capture.append(measure(writer_factory))
    ratios = sorted(c / r for c, r in zip(capture, reference))
    return ratios[len(ratios) // 2], max(capture), max(reference)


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


@pytest.mark.parametrize("boundary_side", ["tail", "carry"])
@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize(
    ("key", "secret_key_pattern"),
    [
        ("auth.credential", r"auth\.credential"),
        ("session/id", r"session/id"),
        ("session id", r"session id"),
    ],
)
def test_bounded_capture_redacts_custom_punctuation_keys_at_every_boundary_offset(
    monkeypatch,
    boundary_side,
    chunked,
    key,
    secret_key_pattern,
):
    monkeypatch.setattr(
        config.errorlog,
        "secret_key_pattern",
        secret_key_pattern,
    )
    sentinel = "ISSUE509_CUSTOM_KEY_SECRET_SENTINEL"
    writer_probe = BoundedCaptureWriter()
    tail_chars = writer_probe._tail_chars
    carry_offset = (
        _REDACTION_STATE_CARRY_CHARS if boundary_side == "carry" else 0
    )
    prefix = ("p" * 70_000) + "\n"
    construct = f'{key}="' + (" " * 9000) + sentinel + ' end"'

    for key_offset in range(len(key) + 1):
        text = (
            prefix
            + construct
            + ("s" * (tail_chars + carry_offset + key_offset - len(construct)))
        )
        assert sentinel not in sanitize_task_message(text)

        writer = BoundedCaptureWriter()
        if chunked:
            for offset in range(0, len(text), 701):
                writer.write(text[offset : offset + 701])
        else:
            writer.write(text)

        captured = writer.getvalue()
        assert sentinel not in captured, (
            f"{boundary_side} boundary leaked {key!r} at offset {key_offset} "
            f"(chunked={chunked})"
        )
        assert sentinel not in sanitize_task_message(captured)


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("gap_after_separator", [0, 70_000])
@pytest.mark.parametrize("gap_before_separator", [70_000, 140_000])
def test_bounded_capture_tracks_default_key_across_long_separator_whitespace(
    chunked,
    gap_after_separator,
    gap_before_separator,
):
    sentinel = "ISSUE509_LONG_WHITESPACE_SECRET_SENTINEL"
    writer_probe = BoundedCaptureWriter()
    tail_chars = writer_probe._tail_chars
    opening = (
        "password"
        + (" " * gap_before_separator)
        + "="
        + (" " * gap_after_separator)
        + '"'
    )
    construct = opening + ("x" * 9000) + " " + sentinel + ' end"'
    boundary_offset = len(opening) + 500
    text = (
        ("p" * 70_000)
        + "\n"
        + construct
        + ("s" * (tail_chars + boundary_offset - len(construct)))
    )
    assert sentinel not in sanitize_task_message(text)

    writer = BoundedCaptureWriter()
    if chunked:
        for offset in range(0, len(text), 701):
            writer.write(text[offset : offset + 701])
    else:
        writer.write(text)

    captured = writer.getvalue()
    assert sentinel not in captured
    assert sentinel not in sanitize_task_message(captured)


@pytest.mark.parametrize("boundary_side", ["tail", "carry"])
@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("value_quote", ["'", '"'])
def test_bounded_capture_redacts_200_character_quoted_custom_keys(
    monkeypatch,
    boundary_side,
    chunked,
    value_quote,
):
    key = "session." + ("a" * 181) + ".credential"
    assert len(key) == 200
    monkeypatch.setattr(
        config.errorlog,
        "secret_key_pattern",
        r"session\.[a-z]{181}\.credential",
    )
    sentinel = "ISSUE509_LONG_CUSTOM_KEY_SECRET_SENTINEL"
    key_quote = '"' if value_quote == "'" else "'"
    prior_assignment = f'{key}="completed" '
    quoted_key = f"{key_quote}{key}{key_quote} = {value_quote}"
    construct = (
        prior_assignment
        + quoted_key
        + ("x" * 9000)
        + "\\"
        + value_quote
        + " escaped "
        + sentinel
        + " value"
        + value_quote
        + "\nSAFE_DIAGNOSTIC_AFTER_VALUE\n"
    )
    writer_probe = BoundedCaptureWriter()
    tail_chars = writer_probe._tail_chars
    boundary_offset = (
        _REDACTION_STATE_CARRY_CHARS if boundary_side == "carry" else 0
    )
    key_offset = len(prior_assignment) + len(key_quote) + 100
    text = (
        ("p" * 70_000)
        + "\n"
        + construct
        + ("s" * (tail_chars + boundary_offset + key_offset - len(construct)))
    )
    assert sentinel not in sanitize_task_message(text)

    writer = BoundedCaptureWriter()
    if chunked:
        for offset in range(0, len(text), 701):
            writer.write(text[offset : offset + 701])
    else:
        writer.write(text)

    captured = writer.getvalue()
    assert sentinel not in captured
    assert sentinel not in sanitize_task_message(captured)
    assert "SAFE_DIAGNOSTIC_AFTER_VALUE" in captured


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


# (text, start, preceding parity, end of the closing quote or None, parity after the text)
# captured from the regex-based implementation that counted trailing backslashes with
# r"\\*$". Its "$" also matched before a final newline, so a newline between the
# backslashes and the quote does not stop them from escaping it.
_UNESCAPED_QUOTE_CASES = [
    ('a"', 0, 0, 2, 0),
    ('a\\"', 0, 0, None, 0),
    ('a\\\\"', 0, 0, 4, 0),
    ('a\\\\\\"', 0, 0, None, 0),
    ('a\\\\\\\\"', 0, 0, 6, 0),
    ('"', 0, 1, None, 0),
    ('"', 0, 0, 1, 0),
    ('\\"', 0, 1, 2, 0),
    ('\\\\"', 0, 1, None, 0),
    ('\\\\\\"', 0, 0, None, 0),
    ('a\\"b"', 0, 0, 5, 0),
    ('a\\\\"b"', 0, 0, 4, 0),
    ('a\\"b\\\\"c"', 0, 0, 7, 0),
    ('a\\\\\\', 0, 0, None, 1),
    ('a\\\\\\\\', 0, 0, None, 0),
    ('\\\\\\', 0, 0, None, 1),
    ('\\\\\\', 0, 1, None, 0),
    ('\\\\\\\\', 0, 1, None, 1),
    ('', 0, 1, None, 1),
    ('ab\\\\\\x', 0, 0, None, 0),
    ('ab\\\\x', 0, 1, None, 0),
    ('a\\\\\\\n"', 0, 0, None, 0),
    ('a\\\\\n"', 0, 0, 5, 0),
    ('\\\\\\\n"', 0, 0, None, 0),
    ('\\\\\\\n"', 0, 1, 5, 0),
    ('\n"', 0, 1, None, 0),
    ('a\n"', 0, 1, 3, 0),
    ('a\\\\\\\n', 0, 0, None, 1),
    ('a\\\\\n', 0, 0, None, 0),
    ('\\\\\\\n', 0, 0, None, 1),
    ('\\\\\\\n', 0, 1, None, 0),
    ('\n', 0, 1, None, 1),
    ('\n', 0, 0, None, 0),
    ('a\\\\\\\n\n', 0, 0, None, 0),
    ('a\\\\\\\r\n', 0, 0, None, 0),
    ('a\\\\\\\r"', 0, 0, 6, 0),
    ('xx\\"', 2, 1, 4, 0),
    ('xx\\\\"', 2, 1, None, 0),
    ('xx\\"y"', 2, 0, 6, 0),
]


@pytest.mark.parametrize(
    ("text", "start", "parity", "closing_end", "parity_after"),
    _UNESCAPED_QUOTE_CASES,
)
def test_find_unescaped_quote_keeps_backslash_parity_semantics(
    text, start, parity, closing_end, parity_after
):
    closing_quote, resulting_parity = _find_unescaped_quote(text, '"', start, parity)

    assert (None if closing_quote is None else closing_quote.end()) == closing_end
    assert resulting_parity == parity_after


@pytest.mark.parametrize("split", ["separate_feeds", "scan_chunks"])
@pytest.mark.parametrize("backslashes", range(6))
def test_tracker_carries_backslash_parity_across_chunk_boundaries(
    monkeypatch, backslashes, split
):
    head = 'password="abc' + "\\" * backslashes
    rest = '" tail'
    tracker = _DroppedPrefixRedactionTracker()
    if split == "separate_feeds":
        tracker.feed(head)
        tracker.feed(rest)
    else:
        monkeypatch.setattr(
            "fast_domain.invoke.io_capture._REDACTION_SCAN_CHUNK_CHARS",
            len(head),
        )
        tracker.feed(head + rest)

    quote_is_escaped = backslashes % 2 == 1
    assert (tracker.state.quoted_value == '"') is quote_is_escaped


_COMPLEXITY_SMALL_UNIT_CHARS = 4 * 1024
_COMPLEXITY_LARGE_UNIT_CHARS = 64 * 1024
_COMPLEXITY_VOLUME_CHARS = 128 * 1024
# The same volume is processed in small and in large units. Linear processing costs the
# same per character either way; the quadratic scans these inputs used to trigger cost
# about 16 times more per character at the large unit. The bound sits between the two,
# so timer noise cannot push a linear run over it and a quadratic one cannot slip under.
_MAX_PER_CHAR_COST_RATIO = 6


def _repeat_to(unit: str, chars: int) -> str:
    return (unit * (chars // len(unit) + 1))[:chars]


def _backslash_run_after_unclosed_sensitive_quote(chars: int) -> str:
    return 'password="' + "\\" * (chars - 11) + "x"


def _many_short_sensitive_openings(chars: int) -> str:
    return _repeat_to("password='a' ", chars)


def _many_short_sensitive_openings_and_a_late_x_dash(chars: int) -> str:
    return _repeat_to("password='a' ", chars - 4) + " x- "


def _many_x_header_openings_before_a_plain_opening(chars: int) -> str:
    return _repeat_to("x-k-key='a' ", chars - 13) + "password='b' "


def _tracker_seconds_per_char(make_text, unit_chars: int) -> float:
    text = make_text(unit_chars)
    units = _COMPLEXITY_VOLUME_CHARS // unit_chars
    best = float("inf")
    for _ in range(2):
        started = perf_counter()
        for _ in range(units):
            tracker = _DroppedPrefixRedactionTracker()
            tracker.feed(text)
            tracker.mask_tail(text)
        best = min(best, perf_counter() - started)
    return best / (units * unit_chars)


@pytest.mark.parametrize(
    "make_text",
    [
        _backslash_run_after_unclosed_sensitive_quote,
        _many_short_sensitive_openings,
        _many_short_sensitive_openings_and_a_late_x_dash,
        _many_x_header_openings_before_a_plain_opening,
    ],
)
def test_redaction_tracker_cost_per_character_does_not_grow_with_text_size(make_text):
    small = _tracker_seconds_per_char(make_text, _COMPLEXITY_SMALL_UNIT_CHARS)
    large = _tracker_seconds_per_char(make_text, _COMPLEXITY_LARGE_UNIT_CHARS)

    print(f"{make_text.__name__}: per-character cost ratio {large / small:.2f}")
    assert large / small < _MAX_PER_CHAR_COST_RATIO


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
