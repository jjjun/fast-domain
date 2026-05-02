"""Shared tag-name validation and normalization rules for assets."""

from __future__ import annotations

import re
from collections.abc import Iterable


ASSET_TAG_NAME_MAX_LENGTH = 255
ASSET_TAG_NAME_PATTERN = r"^[^\r\n\t\x00-\x1f\x7f]+$"
ASSET_TAG_NAME_DESCRIPTION = (
    "Asset tag name. Leading and trailing whitespace is trimmed, empty names "
    "are rejected, control characters including tabs and newlines are rejected, "
    "and names are stored case-folded for case-insensitive matching."
)

_CONTROL_CHARACTER_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f]")


def normalize_asset_tag_name(name: str) -> str:
    """Return the canonical stored form for an asset tag name."""
    if not isinstance(name, str):
        raise ValueError("Tag name must be a string")

    normalized = name.strip().casefold()
    if not normalized:
        raise ValueError("Tag name cannot be empty")
    if len(normalized) > ASSET_TAG_NAME_MAX_LENGTH:
        raise ValueError(
            f"Tag name must be at most {ASSET_TAG_NAME_MAX_LENGTH} characters"
        )
    if _CONTROL_CHARACTER_RE.search(normalized):
        raise ValueError("Tag name cannot contain control characters")
    return normalized


def normalize_asset_tag_names(names: Iterable[str]) -> list[str]:
    """Normalize and de-duplicate tag names while preserving input order."""
    normalized_names: list[str] = []
    seen: set[str] = set()
    for name in names:
        normalized = normalize_asset_tag_name(name)
        if normalized in seen:
            continue
        seen.add(normalized)
        normalized_names.append(normalized)
    return normalized_names
