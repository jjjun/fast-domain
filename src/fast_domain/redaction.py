"""Shared redaction helpers for persisted operational diagnostics."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

MAX_STORED_TRACEBACK_CHARS = 8192
_DEFAULT_SECRET_KEY_PATTERN = r"password|passwd|pwd|token|secret|api[_-]?key|x-[\w-]*(?:token|secret|key)"
_PEM_PATTERN = re.compile(r"-----BEGIN [^-]*?(?:PRIVATE KEY|KEY)-----.*?-----END [^-]*?(?:PRIVATE KEY|KEY)-----", re.DOTALL)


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
    redacted = re.sub(
        r"(?i)(authorization\s*[:=]\s*)(bearer\s+)?([^\r\n]+)",
        r"\1\2[REDACTED]",
        redacted,
    )
    key_pattern = re.compile(
        rf"(?i)((?:{secret_key_pattern})\s*[:=]\s*)(['\"]?)([^'\"\s,;}}]+)(['\"]?)"
    )
    redacted = key_pattern.sub(r"\1\2[REDACTED]\4", redacted)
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
