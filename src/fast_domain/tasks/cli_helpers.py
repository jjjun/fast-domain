"""Small reusable parsers for Invoke task CLI parameters."""

from __future__ import annotations


def parse_csv_values(raw: str | None) -> list[str]:
    """Parse a comma-separated CLI option into a normalized list."""
    if raw is None:
        return []
    return [value.strip() for value in raw.split(",") if value.strip()]


def parse_csv_ints(raw: str | None) -> list[int]:
    """Parse a comma-separated CLI option into integers."""
    values = parse_csv_values(raw)
    try:
        return [int(value) for value in values]
    except ValueError as exc:
        raise ValueError(f"Invalid integer list: {raw}") from exc


def ensure_at_most_one_option(**options: object) -> None:
    """Reject simultaneous values from mutually exclusive CLI options."""
    selected = [name for name, value in options.items() if value]
    if len(selected) > 1:
        raise ValueError(f"Only one of {', '.join(selected)} may be used")


def normalize_mode(
    mode: str,
    *,
    allowed_modes: set[str],
    label: str = "mode",
) -> str:
    """Normalize a CLI mode value and validate it."""
    normalized_mode = mode.replace("-", "_").strip().lower()
    if normalized_mode not in allowed_modes:
        available = ", ".join(sorted(value.replace("_", "-") for value in allowed_modes))
        raise ValueError(
            f"Unsupported {label}: {mode}. Available {label}s: {available}"
        )
    return normalized_mode
