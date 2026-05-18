import pytest

from fast_domain.tasks.cli_helpers import (
    normalize_mode,
    parse_csv_ints,
    parse_csv_values,
)


def test_parse_csv_values_trims_and_drops_empty_values():
    assert parse_csv_values(" alpha, , beta ,, gamma ") == ["alpha", "beta", "gamma"]


def test_parse_csv_values_returns_empty_list_for_none():
    assert parse_csv_values(None) == []


def test_parse_csv_ints_returns_ints():
    assert parse_csv_ints("1, 2,003") == [1, 2, 3]


def test_parse_csv_ints_raises_value_error_for_invalid_value():
    with pytest.raises(ValueError, match="Invalid integer list: 1, x"):
        parse_csv_ints("1, x")


def test_normalize_mode_accepts_dash_and_case_variants():
    assert (
        normalize_mode("Full-Sync", allowed_modes={"full_sync", "missing_only"})
        == "full_sync"
    )


def test_normalize_mode_raises_value_error_with_available_modes():
    with pytest.raises(
        ValueError,
        match="Unsupported sync mode: bad. Available sync modes: full-sync, missing-only",
    ):
        normalize_mode(
            "bad",
            allowed_modes={"full_sync", "missing_only"},
            label="sync mode",
        )
