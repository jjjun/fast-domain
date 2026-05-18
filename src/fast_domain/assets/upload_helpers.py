"""Reusable helpers for asset upload routes."""

from __future__ import annotations

import json

from fastapi import HTTPException

META_FIELD_ERROR = "meta must be a JSON object string"


def parse_meta_field(meta: str | None) -> dict:
    """Parse multipart `meta` payload as a JSON object string."""
    try:
        parsed = json.loads(meta) if meta else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=META_FIELD_ERROR) from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail=META_FIELD_ERROR)
    return parsed
