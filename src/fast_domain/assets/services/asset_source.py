"""Asset registration source validation."""

from fast_domain.exceptions import ValidationError


def normalize_asset_source(source: str | None) -> str:
    """Return a non-empty normalized source for a newly created asset."""
    normalized = (source or "").strip()
    if not normalized:
        raise ValidationError("source is required for new assets")
    return normalized
