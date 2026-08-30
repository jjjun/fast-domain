"""Helpers for parsing fast-domain runtime environment values."""

from __future__ import annotations

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off"}


def parse_bool_env(name: str, raw_value: str) -> bool:
    value = raw_value.strip().lower()
    if value in TRUE_VALUES:
        return True
    if value in FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be a boolean value")


def parse_int_env(name: str, raw_value: str) -> int:
    try:
        return int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def parse_float_env(name: str, raw_value: str, *, unit: str) -> float:
    try:
        return float(raw_value)
    except ValueError as exc:
        raise ValueError(
            f"{name} must be a number of {unit}, got {raw_value!r}"
        ) from exc
