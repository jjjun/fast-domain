"""IO capture utilities for invoke task execution."""

from __future__ import annotations

import io
import re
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
from fast_domain.redaction import (
    DEFAULT_SECRET_KEY_MARKERS,
    DEFAULT_SECRET_KEY_NAMES_PATTERN,
    DEFAULT_SECRET_KEY_PATTERN,
    DEFAULT_X_HEADER_SECRET_KEY_PATTERN,
    PEM_BEGIN_MARKER,
    PEM_BEGIN_PATTERN,
    PEM_END_PATTERN,
    SQL_BLOCK_OPENERS,
    get_secret_key_pattern,
    has_default_secret_key_marker,
    redact_truncated_text,
    sensitive_assignment_key_prefix,
    sensitive_assignment_prefix,
)

_TRUNCATION_BOUNDARY_WINDOW = 8192
_TRUNCATION_BOUNDARY_DELIMITERS = frozenset(",;}]'\"")
_REDACTION_STATE_CARRY_CHARS = 256
_REDACTION_SCAN_CHUNK_CHARS = 64 * 1024
_REDACTION_FEED_BATCH_CHARS = 64 * 1024
# The construct rules come from fast_domain.redaction so that the tracker and the
# masking rules cannot drift apart.
_PEM_BEGIN_PREFIX_PATTERN = re.compile(rf"{PEM_BEGIN_MARKER}[^-]*$")
_SQL_OPENING_PATTERN = re.compile("|".join(re.escape(opener) for opener in SQL_BLOCK_OPENERS))
_SQL_OPENING_MARKERS = SQL_BLOCK_OPENERS
_X_DASH_PATTERN = re.compile(r"(?i)x-")
_DEFAULT_CONSTRUCT_MARKERS = (
    *DEFAULT_SECRET_KEY_MARKERS,
    PEM_BEGIN_MARKER.strip().lower(),
    *(opener.lower() for opener in SQL_BLOCK_OPENERS),
)
_QUOTE_PATTERNS = {
    quote: re.compile(re.escape(quote)) for quote in ("'", '"')
}
_PENDING_SENSITIVE_QUOTE_PATTERN = re.compile(r"(?i)^\s*(?P<quote>['\"])")
_PENDING_SENSITIVE_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)^\s*[:=]\s*(?P<quote>['\"])?",
)


def _sensitive_value_opening_pattern(secret_key_pattern: str) -> re.Pattern[str]:
    """Match a sensitive assignment followed by the opening quote of its value."""
    return re.compile(
        rf"(?i)(?P<prefix>{sensitive_assignment_prefix(secret_key_pattern)})(?P<quote>['\"])"
    )


def _sensitive_assignment_end_pattern(secret_key_pattern: str) -> re.Pattern[str]:
    """Match a sensitive assignment that ends the text, before its value starts."""
    return re.compile(rf"(?i){sensitive_assignment_prefix(secret_key_pattern)}$")


def _sensitive_assignment_key_end_pattern(secret_key_pattern: str) -> re.Pattern[str]:
    """Match a sensitive key and optional whitespace at the end of the text."""
    return re.compile(rf"(?i){sensitive_assignment_key_prefix(secret_key_pattern)}$")


@dataclass(frozen=True)
class _OpenConstructState:
    quoted_value: str | None = None
    quote_escape_parity: int = 0
    pem_block: bool = False
    sql_line: str | None = None
    pending_sensitive_prefix: str | None = None
    pending_sensitive_separator: bool = False
    pending_sensitive_quote: bool = False


class _ForwardSearch:
    """Repeat one regex search over a text for non-decreasing start offsets.

    A search from ``origin`` that found a match, or none, also answers every later
    start up to that match, so walking a text opening by opening never rescans a
    stretch that an earlier search already covered.
    """

    def __init__(self, pattern: re.Pattern[str], text: str) -> None:
        self._pattern = pattern
        self._text = text
        self._origin: int | None = None
        self._match: re.Match[str] | None = None

    def search(self, start: int) -> re.Match[str] | None:
        if self._origin is not None and self._origin <= start:
            match = self._match
            if match is None or match.start() >= start:
                return match
        self._origin = start
        self._match = self._pattern.search(self._text, start)
        return self._match


class _SensitiveOpeningFinder:
    """Find sensitive value openings in one text for non-decreasing start offsets."""

    def __init__(
        self,
        text: str,
        pattern: re.Pattern[str],
        extended_pattern: re.Pattern[str] | None,
    ) -> None:
        self._opening = _ForwardSearch(pattern, text)
        self._x_dash: _ForwardSearch | None = None
        self._extended: _ForwardSearch | None = None
        if extended_pattern is not None:
            self._x_dash = _ForwardSearch(_X_DASH_PATTERN, text)
            self._extended = _ForwardSearch(extended_pattern, text)

    def find(self, start: int) -> re.Match[str] | None:
        opening = self._opening.search(start)
        if self._extended is None or self._x_dash.search(start) is None:
            return opening

        extended_opening = self._extended.search(start)
        if opening is None or (
            extended_opening is not None
            and extended_opening.start() < opening.start()
        ):
            return extended_opening
        return opening


class _DroppedPrefixRedactionTracker:
    """Track redaction constructs that cross the retained tail boundary."""

    def __init__(self) -> None:
        secret_key_pattern = get_secret_key_pattern()
        self._sensitive_key_pattern_is_default = (
            secret_key_pattern == DEFAULT_SECRET_KEY_PATTERN
        )
        self._extended_sensitive_value_pattern = None
        self._extended_sensitive_assignment_prefix_pattern = None
        self._extended_sensitive_assignment_key_pattern = None
        if self._sensitive_key_pattern_is_default:
            # The default pattern is split so the costly x- header part only runs on
            # text that contains "x-".
            self._sensitive_value_pattern = _sensitive_value_opening_pattern(
                DEFAULT_SECRET_KEY_NAMES_PATTERN
            )
            self._sensitive_assignment_prefix_pattern = _sensitive_assignment_end_pattern(
                DEFAULT_SECRET_KEY_NAMES_PATTERN
            )
            self._sensitive_assignment_key_pattern = _sensitive_assignment_key_end_pattern(
                DEFAULT_SECRET_KEY_NAMES_PATTERN
            )
            self._extended_sensitive_value_pattern = _sensitive_value_opening_pattern(
                DEFAULT_X_HEADER_SECRET_KEY_PATTERN
            )
            self._extended_sensitive_assignment_prefix_pattern = (
                _sensitive_assignment_end_pattern(DEFAULT_X_HEADER_SECRET_KEY_PATTERN)
            )
            self._extended_sensitive_assignment_key_pattern = (
                _sensitive_assignment_key_end_pattern(DEFAULT_X_HEADER_SECRET_KEY_PATTERN)
            )
        else:
            self._sensitive_value_pattern = _sensitive_value_opening_pattern(
                secret_key_pattern
            )
            self._sensitive_assignment_prefix_pattern = _sensitive_assignment_end_pattern(
                secret_key_pattern
            )
            self._sensitive_assignment_key_pattern = (
                _sensitive_assignment_key_end_pattern(secret_key_pattern)
            )
        self._carry = ""
        self._state_at_carry_start = _OpenConstructState()
        self.state = _OpenConstructState()

    def feed(self, text: str) -> None:
        for offset in range(0, len(text), _REDACTION_SCAN_CHUNK_CHARS):
            self._feed_chunk(
                text[offset : offset + _REDACTION_SCAN_CHUNK_CHARS]
            )

    def _feed_chunk(self, text: str) -> None:
        combined = self._carry + text
        previous_state = self._state_at_carry_start
        carry_start = max(0, len(combined) - _REDACTION_STATE_CARRY_CHARS)
        if self._has_possible_construct(combined, previous_state):
            self.state = self._scan(combined, previous_state)
            if carry_start:
                self._state_at_carry_start = self._scan(
                    combined[:carry_start],
                    previous_state,
                )
        else:
            self.state = previous_state
            self._state_at_carry_start = previous_state
        if carry_start:
            self._state_at_carry_start = self._include_partial_openers(
                combined,
                carry_start,
                self._state_at_carry_start,
            )
        self._carry = combined[carry_start:]

    def _include_partial_openers(
        self,
        text: str,
        boundary: int,
        state: _OpenConstructState,
    ) -> _OpenConstructState:
        pending_sensitive_prefix = state.pending_sensitive_prefix
        pending_sensitive_separator = state.pending_sensitive_separator
        pending_sensitive_quote = state.pending_sensitive_quote
        if (
            state.quoted_value is None
            and pending_sensitive_prefix is None
            and not pending_sensitive_separator
            and not pending_sensitive_quote
        ):
            prefix = text[:boundary]
            has_sensitive_marker = (
                not self._sensitive_key_pattern_is_default
                or has_default_secret_key_marker(text)
            )
            if has_sensitive_marker:
                pending_sensitive_quote = self._has_sensitive_assignment_prefix_at_end(
                    prefix
                )
                if not pending_sensitive_quote:
                    pending_sensitive_separator = (
                        self._has_sensitive_assignment_key_at_end(prefix)
                    )
                cursor = 0
                opening_finder = self._opening_finder(text)
                while not (
                    pending_sensitive_prefix is not None
                    or pending_sensitive_separator
                    or pending_sensitive_quote
                ):
                    opening = opening_finder.find(cursor)
                    if opening is None:
                        break
                    if opening.start() < boundary < opening.end():
                        partial_prefix = text[opening.start() : boundary]
                        if len(partial_prefix) <= _REDACTION_STATE_CARRY_CHARS:
                            pending_sensitive_prefix = partial_prefix
                        break
                    cursor = opening.end()

        prefix = text[:boundary]
        sql_line = state.sql_line
        if sql_line is None:
            for marker in _SQL_OPENING_MARKERS:
                if any(
                    prefix.endswith(marker[:split])
                    for split in range(1, len(marker))
                ):
                    sql_line = marker
                    break

        pem_block = state.pem_block or (
            PEM_BEGIN_MARKER in prefix
            and _PEM_BEGIN_PREFIX_PATTERN.search(prefix) is not None
        )
        return _OpenConstructState(
            quoted_value=state.quoted_value,
            quote_escape_parity=state.quote_escape_parity,
            pem_block=pem_block,
            sql_line=sql_line,
            pending_sensitive_prefix=pending_sensitive_prefix,
            pending_sensitive_separator=pending_sensitive_separator,
            pending_sensitive_quote=pending_sensitive_quote,
        )

    def _has_sensitive_assignment_prefix_at_end(self, text: str) -> bool:
        if self._sensitive_assignment_prefix_pattern.search(text) is not None:
            return True
        extended_pattern = self._extended_sensitive_assignment_prefix_pattern
        return extended_pattern is not None and extended_pattern.search(text) is not None

    def _has_sensitive_assignment_key_at_end(self, text: str) -> bool:
        if self._sensitive_assignment_key_pattern.search(text) is not None:
            return True
        extended_pattern = self._extended_sensitive_assignment_key_pattern
        return extended_pattern is not None and extended_pattern.search(text) is not None

    def _has_possible_construct(
        self,
        text: str,
        state: _OpenConstructState,
    ) -> bool:
        if (
            state.quoted_value is not None
            or state.pem_block
            or state.sql_line is not None
            or state.pending_sensitive_prefix is not None
            or state.pending_sensitive_separator
            or state.pending_sensitive_quote
        ):
            return True

        if self._sensitive_key_pattern_is_default:
            if text.isascii():
                lowered_text = text.lower()
                return any(
                    marker in lowered_text for marker in _DEFAULT_CONSTRUCT_MARKERS
                )
            return (
                has_default_secret_key_marker(text)
                or PEM_BEGIN_MARKER in text
                or any(opener in text for opener in SQL_BLOCK_OPENERS)
            )

        if (
            self._sensitive_value_pattern.search(text) is not None
            or self._sensitive_assignment_key_pattern.search(text) is not None
            or PEM_BEGIN_PATTERN.search(text) is not None
            or _SQL_OPENING_PATTERN.search(text) is not None
        ):
            return True

        extended_pattern = self._extended_sensitive_value_pattern
        return (
            extended_pattern is not None
            and text.find("x-") >= 0
            and (
                extended_pattern.search(text) is not None
                or self._extended_sensitive_assignment_key_pattern.search(text)
                is not None
            )
        )

    def _scan(
        self,
        text: str,
        state: _OpenConstructState,
    ) -> _OpenConstructState:
        quoted_value = state.quoted_value
        quote_escape_parity = state.quote_escape_parity
        pending_sensitive_prefix = state.pending_sensitive_prefix
        pending_sensitive_separator = state.pending_sensitive_separator
        pending_sensitive_quote = state.pending_sensitive_quote
        cursor = 0
        if pending_sensitive_prefix is not None:
            pending_opening = self._match_sensitive_value_opening(
                pending_sensitive_prefix + text
            )
            if pending_opening is not None:
                quoted_value = pending_opening.group("quote")
                pending_sensitive_prefix = None
                cursor = max(0, pending_opening.end() - len(state.pending_sensitive_prefix))
            else:
                pending_sensitive_prefix = None
        elif pending_sensitive_quote:
            pending_quote = _PENDING_SENSITIVE_QUOTE_PATTERN.match(text)
            if pending_quote is not None:
                quoted_value = pending_quote.group("quote")
                pending_sensitive_quote = False
                cursor = pending_quote.end()
            elif text.strip():
                pending_sensitive_quote = False
        elif pending_sensitive_separator:
            pending_assignment = _PENDING_SENSITIVE_ASSIGNMENT_PATTERN.match(text)
            if pending_assignment is not None:
                pending_sensitive_separator = False
                quote = pending_assignment.group("quote")
                if quote is not None:
                    quoted_value = quote
                    cursor = pending_assignment.end()
                elif not text[pending_assignment.end() :].strip():
                    pending_sensitive_quote = True
                else:
                    pending_sensitive_separator = False
            elif text.strip():
                pending_sensitive_separator = False
        opening_finder = self._opening_finder(text)
        while cursor < len(text):
            if quoted_value is not None:
                closing_quote, quote_escape_parity = _find_unescaped_quote(
                    text,
                    quoted_value,
                    cursor,
                    quote_escape_parity,
                )
                if closing_quote is None:
                    break
                quoted_value = None
                quote_escape_parity = 0
                cursor = closing_quote.end()
                continue

            opening = opening_finder.find(cursor)
            if opening is None:
                break
            quoted_value = opening.group("quote")
            cursor = opening.end()

        if (
            quoted_value is None
            and pending_sensitive_prefix is None
            and not pending_sensitive_separator
            and not pending_sensitive_quote
            and self._has_sensitive_assignment_key_at_end(text)
        ):
            pending_sensitive_separator = True

        pem_block = state.pem_block
        cursor = 0
        while cursor < len(text):
            marker_pattern = PEM_END_PATTERN if pem_block else PEM_BEGIN_PATTERN
            marker = marker_pattern.search(text, cursor)
            if marker is None:
                break
            pem_block = not pem_block
            cursor = marker.end()

        sql_line = state.sql_line
        last_newline = text.rfind("\n")
        if last_newline >= 0:
            sql_line = _find_sql_opening(text, last_newline + 1, len(text))
        elif sql_line is None:
            sql_line = _find_sql_opening(text, 0, len(text))

        return _OpenConstructState(
            quoted_value=quoted_value,
            quote_escape_parity=quote_escape_parity,
            pem_block=pem_block,
            sql_line=sql_line,
            pending_sensitive_prefix=pending_sensitive_prefix,
            pending_sensitive_separator=pending_sensitive_separator,
            pending_sensitive_quote=pending_sensitive_quote,
        )

    def _opening_finder(self, text: str) -> _SensitiveOpeningFinder:
        return _SensitiveOpeningFinder(
            text,
            self._sensitive_value_pattern,
            self._extended_sensitive_value_pattern,
        )

    def _match_sensitive_value_opening(
        self,
        text: str,
    ) -> re.Match[str] | None:
        opening = self._sensitive_value_pattern.match(text)
        extended_pattern = self._extended_sensitive_value_pattern
        extended_opening = (
            extended_pattern.match(text) if extended_pattern is not None else None
        )
        if opening is None or (
            extended_opening is not None and extended_opening.end() > opening.end()
        ):
            return extended_opening
        return opening

    def mask_tail(self, tail: str) -> str:
        carry_length = len(self._carry)
        return _mask_open_tail_context(
            self._carry + tail,
            self._state_at_carry_start,
            carry_length,
            self,
        )


def _find_unescaped_quote(
    text: str,
    quote: str,
    start: int,
    preceding_backslash_parity: int,
) -> tuple[re.Match[str] | None, int]:
    pattern = _QUOTE_PATTERNS[quote]
    cursor = start
    parity = preceding_backslash_parity
    while match := pattern.search(text, cursor):
        parity = _trailing_backslash_parity(text, cursor, match.start(), parity)
        if parity == 0:
            return match, 0
        parity = 0
        cursor = match.end()

    return None, _trailing_backslash_parity(text, cursor, len(text), parity)


def _trailing_backslash_parity(text: str, start: int, end: int, parity: int) -> int:
    """Return the parity of the backslash run that ends ``text[start:end]``.

    ``parity`` carries over when the run covers the whole region. A single final
    newline is skipped before counting, as the ``\\*$`` pattern this replaced did.
    """
    if end > start and text[end - 1] == "\n":
        end -= 1
    count = 0
    if end > start and text[end - 1] == "\\":
        region = text[start:end]
        count = len(region) - len(region.rstrip("\\"))
    if count == end - start:
        return (parity + count) % 2
    return count % 2


def _find_sql_opening(text: str, start: int, end: int) -> str | None:
    opening = _SQL_OPENING_PATTERN.search(text, start, end)
    return opening.group() if opening is not None else None


def _mask_open_tail_context(
    text: str,
    state: _OpenConstructState,
    boundary: int,
    tracker: _DroppedPrefixRedactionTracker,
) -> str:
    if boundary >= len(text):
        return ""

    mask_ends = []
    cursor = 0
    if state.quoted_value is not None:
        closing_quote, _ = _find_unescaped_quote(
            text,
            state.quoted_value,
            0,
            state.quote_escape_parity,
        )
        if closing_quote is None:
            return "[REDACTED]"
        if closing_quote.end() > boundary:
            mask_ends.append(closing_quote.end())
        cursor = closing_quote.end()

    if state.pending_sensitive_quote:
        pending_quote = _PENDING_SENSITIVE_QUOTE_PATTERN.match(text)
        if pending_quote is not None:
            closing_quote, _ = _find_unescaped_quote(
                text,
                pending_quote.group("quote"),
                pending_quote.end(),
                0,
            )
            if closing_quote is None:
                return "[REDACTED]"
            if closing_quote.end() > boundary:
                mask_ends.append(closing_quote.end())
            cursor = closing_quote.end()

    if state.pending_sensitive_prefix is not None:
        pending_text = state.pending_sensitive_prefix + text
        pending_opening = tracker._match_sensitive_value_opening(pending_text)
        if pending_opening is not None:
            closing_quote, _ = _find_unescaped_quote(
                pending_text,
                pending_opening.group("quote"),
                pending_opening.end(),
                0,
            )
            if closing_quote is None:
                return "[REDACTED]"
            text_boundary = len(state.pending_sensitive_prefix) + boundary
            if closing_quote.end() > text_boundary:
                mask_ends.append(closing_quote.end() - len(state.pending_sensitive_prefix))
            cursor = max(0, closing_quote.end() - len(state.pending_sensitive_prefix))
        else:
            return "[REDACTED]"

    if state.pending_sensitive_separator:
        pending_assignment = _PENDING_SENSITIVE_ASSIGNMENT_PATTERN.match(text)
        if pending_assignment is not None:
            quote = pending_assignment.group("quote")
            if quote is not None:
                closing_quote, _ = _find_unescaped_quote(
                    text,
                    quote,
                    pending_assignment.end(),
                    0,
                )
                if closing_quote is None:
                    return "[REDACTED]"
                if closing_quote.end() > boundary:
                    mask_ends.append(closing_quote.end())
                cursor = closing_quote.end()

    opening_finder = tracker._opening_finder(text)
    while opening := opening_finder.find(cursor):
        closing_quote, _ = _find_unescaped_quote(
            text,
            opening.group("quote"),
            opening.end(),
            0,
        )
        if closing_quote is None:
            if opening.start() <= boundary:
                return "[REDACTED]"
            break
        if opening.start() <= boundary and closing_quote.end() > boundary:
            mask_ends.append(closing_quote.end())
        cursor = closing_quote.end()

    pem_block = state.pem_block
    pem_started_before_boundary = state.pem_block
    cursor = 0
    while True:
        marker_pattern = PEM_END_PATTERN if pem_block else PEM_BEGIN_PATTERN
        marker = marker_pattern.search(text, cursor)
        if marker is None:
            if pem_block and pem_started_before_boundary:
                return "[REDACTED]"
            break
        if pem_block:
            if pem_started_before_boundary and marker.end() > boundary:
                mask_ends.append(marker.end())
            pem_block = False
            pem_started_before_boundary = False
        else:
            if marker.start() > boundary:
                break
            pem_block = True
            pem_started_before_boundary = True
        cursor = marker.end()

    sql_openings = [0] if state.sql_line is not None else []
    sql_openings.extend(
        opening.start()
        for opening in _SQL_OPENING_PATTERN.finditer(text)
        if opening.start() <= boundary
    )
    for opening_start in sql_openings:
        newline = text.find("\n", opening_start)
        if newline < 0:
            return "[REDACTED]"
        if newline >= boundary:
            mask_ends.append(newline)

    mask_end = max(mask_ends, default=boundary)
    if mask_end <= boundary:
        return text[boundary:]
    return "[REDACTED]" + text[mask_end:]


def _mask_incomplete_sql_head(text: str) -> str:
    cursor = 0
    while opening := _SQL_OPENING_PATTERN.search(text, cursor):
        opening_index = opening.start()
        line_end = text.find("\n", opening_index)
        if line_end < 0:
            line_end = len(text)
        content_end = line_end - 1 if line_end > opening.end() and text[line_end - 1] == "\r" else line_end
        if content_end <= opening.end() or text[content_end - 1] != "]":
            return text[:opening_index] + "[REDACTED]"
        cursor = content_end
    return text


class BoundedCaptureWriter:
    """Text writer retaining the exact head and tail of bounded task output."""

    def __init__(self, max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS):
        self.max_chars = max(0, max_chars)
        marker_chars = min(len(MESSAGE_TRUNCATED_MARKER), self.max_chars)
        available_chars = self.max_chars - marker_chars
        self._head_chars = (available_chars + 1) // 2
        self._tail_chars = available_chars // 2
        self._tail_storage_chars = (
            self._tail_chars + _REDACTION_FEED_BATCH_CHARS
            if self._tail_chars
            else 0
        )
        self._initial = io.StringIO()
        self._head = ""
        self._tail: deque[str] = deque()
        self._tail_length = 0
        self._truncated = False
        self._tail_preceding_char: str | None = None
        self._last_input_char: str | None = None
        self._tail_state_tracker = _DroppedPrefixRedactionTracker()

    @property
    def truncated(self) -> bool:
        return self._truncated

    def write(self, data: str) -> int:
        if not isinstance(data, str):
            raise TypeError(f"string argument expected, got '{type(data).__name__}'")
        data_length = len(data)
        if not data_length:
            return 0

        if not self._truncated:
            retained = self._initial.tell()
            if retained + data_length <= self.max_chars:
                self._initial.write(data)
                self._last_input_char = data[-1]
                return data_length
            self._start_truncating(data)
        else:
            self._append_tail(data)
        self._last_input_char = data[-1]
        return data_length

    def _start_truncating(self, data: str) -> None:
        initial = self._initial.getvalue()
        if self._tail_chars:
            tail_boundary = max(
                0,
                len(initial) + len(data) - self._tail_storage_chars,
            )
            if tail_boundary <= len(initial):
                self._tail_state_tracker.feed(initial[:tail_boundary])
            else:
                self._tail_state_tracker.feed(initial)
                self._tail_state_tracker.feed(
                    data[: tail_boundary - len(initial)]
                )
        self._initial.close()
        self._truncated = True
        self._head = (initial + data[: self._head_chars])[: self._head_chars]
        if self._tail_storage_chars:
            if len(data) >= self._tail_storage_chars:
                preceding_char = (
                    data[-self._tail_chars - 1]
                    if len(data) > self._tail_chars
                    else self._last_input_char
                )
                self._append_tail(
                    data[-self._tail_storage_chars :],
                    preceding_char=preceding_char,
                    track_dropped=False,
                )
            else:
                initial_chars = self._tail_storage_chars - len(data)
                tail_start = len(initial) - initial_chars
                preceding_char = initial[tail_start - 1] if tail_start > 0 else None
                self._append_tail(
                    initial[-initial_chars:] + data,
                    preceding_char=preceding_char,
                    track_dropped=False,
                )

    def _append_tail(
        self,
        data: str,
        *,
        preceding_char: str | None = None,
        track_dropped: bool = True,
    ) -> None:
        if self._tail_storage_chars <= 0 or not data:
            return
        data_length = len(data)
        if data_length >= self._tail_storage_chars:
            if track_dropped:
                self._tail_state_tracker.feed("".join(self._tail))
            if data_length > self._tail_storage_chars:
                if track_dropped:
                    self._tail_state_tracker.feed(
                        data[: -self._tail_storage_chars]
                    )
                self._tail_preceding_char = data[-self._tail_chars - 1]
            else:
                self._tail_preceding_char = preceding_char or self._last_input_char
            self._tail.clear()
            retained = data[-self._tail_storage_chars :]
            self._tail.append(retained)
            self._tail_length = len(retained)
            return

        self._tail.append(data)
        self._tail_length += data_length
        if self._tail_length > self._tail_storage_chars:
            overflow = self._tail_length - (
                self._tail_chars if track_dropped else self._tail_storage_chars
            )
            dropped_chunks: list[str] = []
            while overflow > 0:
                first = self._tail[0]
                if len(first) <= overflow:
                    if track_dropped:
                        dropped_chunks.append(first)
                    self._tail.popleft()
                    self._tail_length -= len(first)
                    overflow -= len(first)
                    self._tail_preceding_char = first[-1]
                else:
                    if track_dropped:
                        dropped_chunks.append(first[:overflow])
                    self._tail[0] = first[overflow:]
                    self._tail_length -= overflow
                    self._tail_preceding_char = first[overflow - 1]
                    overflow = 0
            if dropped_chunks:
                self._tail_state_tracker.feed(
                    dropped_chunks[0]
                    if len(dropped_chunks) == 1
                    else "".join(dropped_chunks)
                )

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

        stored_tail = "".join(self._tail)
        if self._tail_chars and len(stored_tail) > self._tail_chars:
            dropped = stored_tail[: -self._tail_chars]
            self._tail_state_tracker.feed(dropped)
            self._tail_preceding_char = dropped[-1]
            stored_tail = stored_tail[-self._tail_chars :]
            self._tail.clear()
            self._tail.append(stored_tail)
            self._tail_length = len(stored_tail)

        tail = self._tail_state_tracker.mask_tail(stored_tail)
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

        safe_head = redact_truncated_text(_mask_incomplete_sql_head(head))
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
