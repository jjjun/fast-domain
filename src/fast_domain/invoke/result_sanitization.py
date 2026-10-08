"""Task result and message sanitization helpers."""

import json
import logging
import re
from collections.abc import Mapping as MappingABC
from typing import Any

from fast_domain.redaction import get_secret_key_pattern, redact_sensitive_text

DEFAULT_MAX_STORED_MESSAGE_CHARS = 65536
MESSAGE_TRUNCATED_MARKER = "\n...[message truncated]...\n"
_JSON_SEPARATORS = (",", ":")

logger = logging.getLogger(__name__)


def truncate_task_message(
    message: str,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> str:
    """Limit task output while preserving both the beginning and the end."""
    if max_chars <= 0:
        return ""
    if len(message) <= max_chars:
        return message

    marker = MESSAGE_TRUNCATED_MARKER
    if max_chars <= len(marker):
        return marker[:max_chars]

    available_chars = max_chars - len(marker)
    head_chars = (available_chars + 1) // 2
    tail_chars = available_chars // 2
    tail = message[-tail_chars:] if tail_chars else ""
    return message[:head_chars] + marker + tail


def sanitize_task_message(
    message: str,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> str:
    """Redact credentials and cap task output text."""
    return truncate_task_message(redact_sensitive_text(message), max_chars)


def sanitize_task_result(
    result: Any,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> dict[str, Any] | None:
    """Return a JSON-safe task result mapping for TaskLog.option_json."""
    mapped = _coerce_task_result_mapping(result)
    if mapped is None:
        return None

    sensitive_key_pattern = re.compile(
        rf"(?:{get_secret_key_pattern()})$",
        re.IGNORECASE,
    )
    sanitized = _sanitize_json_values(mapped, sensitive_key_pattern)
    try:
        result_json = _compact_json(sanitized)
    except (TypeError, ValueError):
        return None

    if max_chars <= 0:
        return {"_truncated": True, "json": ""}
    if len(result_json) <= max_chars:
        return sanitized
    return _truncate_result_json(result_json, max_chars)


def normalize_max_stored_message_chars(value: Any) -> int:
    """Return a usable stored-message cap, falling back on invalid config."""
    if isinstance(value, bool):
        return DEFAULT_MAX_STORED_MESSAGE_CHARS

    try:
        return int(value)
    except (TypeError, ValueError):
        return DEFAULT_MAX_STORED_MESSAGE_CHARS


def _sanitize_json_values(value: Any, sensitive_key_pattern: re.Pattern[str]) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, list):
        return [_sanitize_json_values(item, sensitive_key_pattern) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_json_values(item, sensitive_key_pattern) for item in value]
    if isinstance(value, MappingABC):
        return {
            key: (
                "[REDACTED]"
                if isinstance(key, str) and sensitive_key_pattern.search(key.strip())
                else _sanitize_json_values(item, sensitive_key_pattern)
            )
            for key, item in value.items()
        }
    return value


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=_JSON_SEPARATORS)


def _coerce_task_result_mapping(result: Any) -> dict[str, Any] | None:
    if isinstance(result, MappingABC):
        return dict(result)

    to_dict = getattr(result, "to_dict", None)
    if to_dict is None or not callable(to_dict):
        return None

    try:
        mapped = to_dict()
    except Exception as exc:
        logger.warning("Failed to serialize task result via to_dict(): %s", exc)
        return None

    return dict(mapped) if isinstance(mapped, MappingABC) else None


def _truncate_result_json(result_json: str, max_chars: int) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "_truncated": True,
        "json": truncate_task_message(result_json, max_chars),
    }
    while len(_compact_json(payload)) > max_chars and payload["json"]:
        overflow = len(_compact_json(payload)) - max_chars
        payload["json"] = payload["json"][: max(0, len(payload["json"]) - overflow - 1)]
    return payload
