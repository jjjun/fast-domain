"""Shared redaction helpers for persisted operational diagnostics."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

MAX_STORED_TRACEBACK_CHARS = 8192
# The default sensitive-key rule has two parts: plain key names, and x- header names that
# end in token/secret/key. They are published separately because the truncation tracker in
# fast_domain.invoke.io_capture scans for them separately.
DEFAULT_SECRET_KEY_NAMES_PATTERN = r"password|passwd|pwd|token|secret|api[_-]?key"
DEFAULT_X_HEADER_SECRET_KEY_PATTERN = r"(?<![\w-])(?=[\w-]*x-)[\w-]*(?:token|secret|key)"
DEFAULT_SECRET_KEY_PATTERN = f"{DEFAULT_SECRET_KEY_NAMES_PATTERN}|{DEFAULT_X_HEADER_SECRET_KEY_PATTERN}"
# Markers present in every key DEFAULT_SECRET_KEY_PATTERN matches. Callers use them as a
# cheap prefilter, so keep them in step with the case-insensitive pattern.
DEFAULT_SECRET_KEY_MARKERS = (
    "password",
    "passwd",
    "pwd",
    "token",
    "secret",
    "apikey",
    "api_key",
    "api-key",
    "x-",
)
_DEFAULT_SECRET_KEY_MARKER_PATTERN = re.compile(
    "|".join(re.escape(marker) for marker in DEFAULT_SECRET_KEY_MARKERS),
    re.IGNORECASE,
)
# Every character that re.IGNORECASE treats as equal to a marker's first letter, listed
# literally because a case-insensitive class is measurably slower on the capture hot path.
# test_default_secret_key_marker_initials_cover_every_case_folded_initial checks this list
# against all cased Unicode characters, so it fails if the markers change without it.
_DEFAULT_SECRET_KEY_MARKER_INITIAL_PATTERN = re.compile("[pPtTsSaAxXſ]")


def has_default_secret_key_marker(text: str) -> bool:
    """Return whether text contains a marker using the default rule's case folding."""
    if text.isascii():
        lowered_text = text.lower()
        return any(marker in lowered_text for marker in DEFAULT_SECRET_KEY_MARKERS)
    if _DEFAULT_SECRET_KEY_MARKER_INITIAL_PATTERN.search(text) is None:
        return False
    return _DEFAULT_SECRET_KEY_MARKER_PATTERN.search(text) is not None


PEM_BEGIN_MARKER = "-----BEGIN "
PEM_END_MARKER = "-----END "
PEM_BEGIN_PATTERN = re.compile(rf"{PEM_BEGIN_MARKER}[^-]*?(?:PRIVATE KEY|KEY)-----")
PEM_END_PATTERN = re.compile(rf"{PEM_END_MARKER}[^-]*?(?:PRIVATE KEY|KEY)-----")
# SQLAlchemy error blocks whose whole line is masked by _redact_sql_blocks.
SQL_BLOCK_OPENERS = ("[SQL:", "[parameters:")
# Value-shaped rules: password hashes and email addresses carry no preceding "key: value"
# marker (they surface bare inside SQLAlchemy [parameters: ...] blocks or a DETAIL line), so
# they need dedicated patterns.
_ARGON2_HASH_PATTERN = re.compile(r"\$argon2[a-z0-9]*\$[^\s'\"]+")
_BCRYPT_HASH_PATTERN = re.compile(r"\$2[aby]\$[^\s'\"]+")
_SCRYPT_HASH_PATTERN = re.compile(r"\$scrypt\$[^\s'\"]+")
_EMAIL_PATTERN = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL_AUTHORITY_PATTERN = re.compile(
    r'''(?<![A-Za-z0-9+.-])(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*://)(?P<authority>[^\s/?#<>"']+)'''
)
_QUERY_CREDENTIAL_PATTERN = re.compile(
    r"(?i)([?&#](?:key|api[_-]?key|access[_-]?key|access[_-]?token|refresh[_-]?token"
    r"|id[_-]?token|token|client[_-]?secret|secret|password|passwd|pwd|sig|signature"
    r"|x-amz-signature|x-amz-security-token|x-goog-signature)=)[^&#\s'\"<>]+"
)


def redact_url_userinfo(
    text: str,
    *,
    replacement: str = "[REDACTED]",
    preserve_username: bool = True,
) -> str:
    """Mask URL userinfo while retaining the scheme, host, and URL suffix."""

    def redact_authority(match: re.Match[str]) -> str:
        userinfo, separator, host = match.group("authority").rpartition("@")
        if not separator or not host:
            return match.group(0)
        if preserve_username:
            username, password_separator, _ = userinfo.partition(":")
            masked_userinfo = f"{username}:{replacement}" if password_separator else replacement
        else:
            masked_userinfo = replacement
        return f"{match.group('scheme')}{masked_userinfo}@{host}"

    return _URL_AUTHORITY_PATTERN.sub(redact_authority, text)


def redact_proxy_url(url: str) -> str:
    """Strip any userinfo from a proxy URL so it is safe to log."""
    redacted = redact_url_userinfo(url, replacement="***", preserve_username=False)
    if redacted != url:
        return redacted
    _, separator, after_last_at = url.rpartition("@")
    if not separator:
        return url
    scheme, scheme_separator, _ = url.partition("://")
    prefix = f"{scheme}{scheme_separator}" if scheme_separator else ""
    return f"{prefix}***@{after_last_at}"


def get_secret_key_pattern(secret_key_pattern: str | None = None) -> str:
    """Return the configured sensitive-key pattern, falling back to the default."""
    if secret_key_pattern:
        return secret_key_pattern
    try:
        from fast_domain.config import config

        settings = config.errorlog
    except Exception:
        settings = None
    return getattr(settings, "secret_key_pattern", DEFAULT_SECRET_KEY_PATTERN)


def sensitive_assignment_key_prefix(secret_key_pattern: str) -> str:
    """Return the regex source for an optionally quoted sensitive key and whitespace."""
    return rf"['\"]?(?:{secret_key_pattern})['\"]?\s*"


def sensitive_assignment_prefix(secret_key_pattern: str) -> str:
    """Return the regex source for an optionally quoted sensitive key and its separator.

    This is the ``key: `` / ``"key" = `` prefix that the key-value masking rule matches
    before a value; io_capture's truncation tracker reuses it so both agree on keys.
    """
    return rf"{sensitive_assignment_key_prefix(secret_key_pattern)}[:=]\s*"


def _redact_pem_blocks(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    while begin := PEM_BEGIN_PATTERN.search(text, cursor):
        end = PEM_END_PATTERN.search(text, begin.end())
        if end is None:
            break
        parts.append(text[cursor : begin.start()])
        parts.append("[REDACTED PEM]")
        cursor = end.end()
    parts.append(text[cursor:])
    return "".join(parts)


# SQLAlchemy renders each block on its own line (see StatementError._sql_message), so
# each line can be checked once for an opener and a closing bracket. The final bracket is
# used because a non-greedy "[parameters:.*?]" stops at the FIRST "]", so a bound value
# containing a literal "]" (or a "[REDACTED]" injected by an earlier substitution) would
# truncate the match and leave the rest of the block unredacted. Apply these blocks
# before keyword and value substitutions run.
def _redact_sql_blocks(text: str, opening_token: str, replacement: str) -> str:
    parts: list[str] = []
    line_start = 0
    while line_start < len(text):
        newline = text.find("\n", line_start)
        line_end = len(text) if newline == -1 else newline
        line = text[line_start:line_end]
        content_end = len(line)
        if newline != -1 and line.endswith("\r"):
            content_end -= 1
        opening = line.find(opening_token)
        if opening >= 0 and content_end > 0 and line[content_end - 1] == "]":
            parts.append(line[:opening])
            parts.append(replacement)
            parts.append(line[content_end:])
        else:
            parts.append(line)
        if newline == -1:
            break
        parts.append("\n")
        line_start = newline + 1
    return "".join(parts)


def redact_sensitive_text(
    text: str,
    *,
    secret_key_pattern: str | None = None,
    extra_patterns: Iterable[str] | None = None,
    environment_secret_keys: Iterable[str] | None = None,
) -> str:
    """Mask credentials, private keys, configured patterns, and environment values."""
    settings = None
    if secret_key_pattern is None or extra_patterns is None or environment_secret_keys is None:
        try:
            from fast_domain.config import config

            settings = config.errorlog
        except Exception:
            settings = None
        extra_patterns = extra_patterns if extra_patterns is not None else getattr(settings, "redact_patterns", ())
        environment_secret_keys = environment_secret_keys if environment_secret_keys is not None else getattr(settings, "environment_secret_keys", ())
    secret_key_pattern = get_secret_key_pattern(
        secret_key_pattern or getattr(settings, "secret_key_pattern", None)
    )
    redacted = _redact_pem_blocks(text)
    for opener in SQL_BLOCK_OPENERS:
        redacted = _redact_sql_blocks(redacted, opener, f"{opener} REDACTED]")
    redacted = re.sub(
        r"(?i)(authorization\s*[:=]\s*)(bearer\s+)?([^\r\n]+)",
        r"\1\2[REDACTED]",
        redacted,
    )
    redacted = redact_url_userinfo(redacted)
    redacted = _QUERY_CREDENTIAL_PATTERN.sub(r"\1[REDACTED]", redacted)
    key_pattern = re.compile(
        rf"(?i)(?P<prefix>{sensitive_assignment_prefix(secret_key_pattern)})"
        r"(?:(?P<quoted_value>(?P<value_quote>['\"])(?!\[REDACTED\])"
        r"(?:\\[\s\S]|\\\Z|(?!(?P=value_quote))[^\\])*"
        r"(?:(?P<closing_quote>(?P=value_quote))|\Z))"
        r"|(?P<bare_value>(?!\[REDACTED\])[^'\"\s,;}}]+))"
    )

    def redact_key_value(match: re.Match[str]) -> str:
        quoted_value = match.group("quoted_value")
        if quoted_value is None:
            value = "[REDACTED]"
        else:
            quote = match.group("value_quote")
            closing_quote = match.group("closing_quote")
            if closing_quote is None:
                value = f"{quote}[REDACTED]"
            else:
                value = f"{quote}[REDACTED]{closing_quote}"
        return f"{match.group('prefix')}{value}"

    redacted = key_pattern.sub(redact_key_value, redacted)
    redacted = _ARGON2_HASH_PATTERN.sub("[REDACTED]", redacted)
    redacted = _BCRYPT_HASH_PATTERN.sub("[REDACTED]", redacted)
    redacted = _SCRYPT_HASH_PATTERN.sub("[REDACTED]", redacted)
    redacted = _EMAIL_PATTERN.sub("[REDACTED]", redacted)
    for pattern in extra_patterns:
        redacted = re.sub(pattern, "[REDACTED]", redacted, flags=re.IGNORECASE)
    for key in environment_secret_keys:
        value = os.environ.get(key)
        if value:
            redacted = redacted.replace(value, "[REDACTED]")
    return redacted


def redact_truncated_text(
    text: str,
) -> str:
    """Redact a truncated text segment, including incomplete PEM blocks."""
    first_end = PEM_END_PATTERN.search(text)
    first_begin = PEM_BEGIN_PATTERN.search(text)
    if first_end is not None and (
        first_begin is None or first_end.start() < first_begin.start()
    ):
        text = "[REDACTED PEM]" + text[first_end.end() :]

    cursor = 0
    while begin := PEM_BEGIN_PATTERN.search(text, cursor):
        end = PEM_END_PATTERN.search(text, begin.end())
        if end is None:
            text = text[: begin.start()] + "[REDACTED PEM]"
            break
        cursor = end.end()

    return redact_sensitive_text(text)


def sanitize_traceback(text: str, **redaction_options: object) -> str:
    redacted = redact_sensitive_text(text, **redaction_options)
    if len(redacted) <= MAX_STORED_TRACEBACK_CHARS:
        return redacted
    suffix = "\n...[traceback truncated]"
    return redacted[: MAX_STORED_TRACEBACK_CHARS - len(suffix)] + suffix
