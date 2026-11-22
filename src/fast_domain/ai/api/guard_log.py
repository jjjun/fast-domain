"""Log helpers shared by the auth guard and the transport error log.

Both write to the logger named ``fast_domain.ai.api.auth_guard`` (the AI guide
names it), so the logger is created under that name here and not under this
module's.
"""

from __future__ import annotations

from fast_domain import get_fast_domain_logger

logger = get_fast_domain_logger("fast_domain.ai.api.auth_guard")

# Values that came from outside (a verified token, a request header, a remote
# document) are shown with repr, cut to this length.
MAX_LOGGED_VALUE_LENGTH = 200


def log_info(mount_name: str | None, message: str, *args) -> None:
    """Log an INFO line; an extra mount's lines end with ``mount=<name>``."""
    if mount_name is None:
        logger.info(message, *args)
    else:
        logger.info(message + " mount=%s", *args, mount_name)


def loggable(value) -> str:
    """``repr`` of a value that came from outside, at most 200 characters.

    Used for a claim of a verified token, a request header and, in ``ai.doctor``,
    a value of a remote document. ``repr`` escapes newlines and other control
    characters, so a value cannot forge a log or output line.
    """
    text = repr(value)
    if len(text) <= MAX_LOGGED_VALUE_LENGTH:
        return text
    return text[: MAX_LOGGED_VALUE_LENGTH - 3] + "..."
