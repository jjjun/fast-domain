"""Classification and sanitization for yt-dlp download errors."""

from __future__ import annotations

from enum import Enum

from fast_domain.redaction import redact_proxy_url


class DownloadFailureKind(str, Enum):
    """Classifications for yt-dlp failures that affect retry handling."""

    RATE_LIMITED = "rate_limited"
    BOT_CHECK = "bot_check"
    GVS_FORBIDDEN = "gvs_forbidden"
    FORMAT_UNAVAILABLE = "format_unavailable"
    PERMANENT = "permanent"
    UNKNOWN = "unknown"


class YtdlpConfigurationError(ValueError):
    """The yt-dlp settings cannot be turned into a safe command line."""


class DownloadError(RuntimeError):
    """A sanitized yt-dlp error with a retry-relevant failure kind."""

    def __init__(self, message: str, *, kind: DownloadFailureKind):
        super().__init__(message)
        self.kind = kind


def classify_download_failure(value: str) -> DownloadFailureKind:
    """Classify redacted, untruncated yt-dlp output for retry decisions."""
    normalized = value.casefold()
    if "http error 429" in normalized:
        return DownloadFailureKind.RATE_LIMITED
    if "sign in to confirm you're not a bot" in normalized:
        return DownloadFailureKind.BOT_CHECK
    if any(
        signal in normalized
        for signal in (
            "private video",
            "video unavailable",
            "this video has been removed",
            "members-only",
            "does not pass filter",
        )
    ):
        return DownloadFailureKind.PERMANENT
    if "http error 403" in normalized and (
        "fragment" in normalized or "[download]" in normalized
    ):
        return DownloadFailureKind.GVS_FORBIDDEN
    if (
        "requested format is not available" in normalized
        or "no video formats found" in normalized
    ):
        return DownloadFailureKind.FORMAT_UNAVAILABLE
    return DownloadFailureKind.UNKNOWN


def sanitize_download_error(value: object, *, max_length: int | None = 2048) -> str:
    """Normalize external tool errors before storing or returning them."""
    text = _redact_download_secrets(str(value or ""))
    chars: list[str] = []
    previous_space = False
    for char in text:
        if char in "\r\n\t" or char == " ":
            if not previous_space:
                chars.append(" ")
                previous_space = True
            continue
        if ord(char) < 32 or ord(char) == 127:
            continue
        chars.append(char)
        previous_space = False
        if max_length is not None and len(chars) >= max_length:
            break
    return "".join(chars).strip()


def _redact_download_secrets(value: str) -> str:
    """Remove credentials and provider tokens from external-tool diagnostics."""
    import re

    value = re.sub(
        r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/@]*:[^\s/@]*@[^\s]+",
        lambda match: redact_proxy_url(match.group(0)),
        value,
    )
    value = re.sub(
        r"""(?i)(?<![A-Za-z0-9_])"""
        r"""(po_?token|potoken|access_token|refresh_token|id_token|token|api_?key|key|authorization)"""
        r"""=([^\s&"']+)""",
        r"\1=***",
        value,
    )
    return re.sub(
        r'(?i)("(?:po_?token|potoken|access_token|refresh_token|id_token|token|api_?key|key|authorization)"'
        r'\s*:\s*")[^"]+',
        r"\1***",
        value,
    )
