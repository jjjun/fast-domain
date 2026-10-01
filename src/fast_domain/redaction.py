"""Shared redaction helpers for persisted operational diagnostics."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

MAX_STORED_TRACEBACK_CHARS = 8192
_DEFAULT_SECRET_KEY_PATTERN = r"password|passwd|pwd|token|secret|api[_-]?key|x-[\w-]*(?:token|secret|key)"
_PEM_PATTERN = re.compile(r"-----BEGIN [^-]*?(?:PRIVATE KEY|KEY)-----.*?-----END [^-]*?(?:PRIVATE KEY|KEY)-----", re.DOTALL)
# Value-shaped rules: password hashes and email addresses carry no preceding "key: value"
# marker (they surface bare inside SQLAlchemy [parameters: ...] blocks or a DETAIL line), so
# they need dedicated patterns.
_ARGON2_HASH_PATTERN = re.compile(r"\$argon2[a-z0-9]*\$[^\s'\"]+")
_BCRYPT_HASH_PATTERN = re.compile(r"\$2[aby]\$[^\s'\"]+")
_SCRYPT_HASH_PATTERN = re.compile(r"\$scrypt\$[^\s'\"]+")
_EMAIL_PATTERN = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# SQLAlchemy renders each of these on its own line (see StatementError._sql_message), so
# anchoring to end-of-line/end-of-string is safe. Anchoring here also matters for
# correctness: a non-greedy "[parameters:.*?]" stops at the FIRST "]", so a bound value
# containing a literal "]" (or a "[REDACTED]" injected by an earlier substitution) would
# truncate the match and leave the rest of the block unredacted. These two patterns are
# therefore applied before any other substitution runs.
_SQL_STATEMENT_BLOCK_PATTERN = re.compile(r"\[SQL:.*\](?=\r?\n|\Z)")
_SQL_PARAMETERS_BLOCK_PATTERN = re.compile(r"\[parameters:.*\](?=\r?\n|\Z)")


def redact_sensitive_text(
    text: str,
    *,
    secret_key_pattern: str | None = None,
    extra_patterns: Iterable[str] | None = None,
    environment_secret_keys: Iterable[str] | None = None,
) -> str:
    """Mask credentials, private keys, configured patterns, and environment values."""
    if secret_key_pattern is None or extra_patterns is None or environment_secret_keys is None:
        try:
            from fast_domain.config import config

            settings = config.errorlog
        except Exception:
            settings = None
        secret_key_pattern = secret_key_pattern or getattr(settings, "secret_key_pattern", _DEFAULT_SECRET_KEY_PATTERN)
        extra_patterns = extra_patterns if extra_patterns is not None else getattr(settings, "redact_patterns", ())
        environment_secret_keys = environment_secret_keys if environment_secret_keys is not None else getattr(settings, "environment_secret_keys", ())
    redacted = _PEM_PATTERN.sub("[REDACTED PEM]", text)
    redacted = _SQL_STATEMENT_BLOCK_PATTERN.sub("[SQL: REDACTED]", redacted)
    redacted = _SQL_PARAMETERS_BLOCK_PATTERN.sub("[parameters: REDACTED]", redacted)
    redacted = re.sub(
        r"(?i)(authorization\s*[:=]\s*)(bearer\s+)?([^\r\n]+)",
        r"\1\2[REDACTED]",
        redacted,
    )
    key_pattern = re.compile(
        rf"(?i)((?:{secret_key_pattern})\s*[:=]\s*)(['\"]?)([^'\"\s,;}}]+)(['\"]?)"
    )
    redacted = key_pattern.sub(r"\1\2[REDACTED]\4", redacted)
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


def sanitize_traceback(text: str, **redaction_options: object) -> str:
    redacted = redact_sensitive_text(text, **redaction_options)
    if len(redacted) <= MAX_STORED_TRACEBACK_CHARS:
        return redacted
    suffix = "\n...[traceback truncated]"
    return redacted[: MAX_STORED_TRACEBACK_CHARS - len(suffix)] + suffix
