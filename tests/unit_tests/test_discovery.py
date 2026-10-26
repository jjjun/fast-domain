"""Unit tests for shared discovery helpers."""

from fast_domain.discovery import split_prefix_violations


def test_split_prefix_violations_separates_disallowed_packages():
    importable, failures = split_prefix_violations(
        ["outside.routes", "fast_domain.auth.api", "other.routes"],
        {"fast_domain."},
    )

    assert importable == ["fast_domain.auth.api"]
    assert [failure.target for failure in failures] == ["outside.routes", "other.routes"]
    assert failures[0].target_type == "package"
    assert failures[0].exception_type == "ValueError"
    assert "not in allowed list" in failures[0].message


def test_split_prefix_violations_accepts_comma_separated_string():
    importable, failures = split_prefix_violations(
        "fast_domain.auth.api, outside.routes", {"fast_domain."}
    )

    assert importable == ["fast_domain.auth.api"]
    assert [failure.target for failure in failures] == ["outside.routes"]


def test_split_prefix_violations_skips_check_without_allowed_prefixes():
    importable, failures = split_prefix_violations(["outside.routes"], set())

    assert importable == ["outside.routes"]
    assert failures == []


def test_split_prefix_violations_handles_no_packages():
    assert split_prefix_violations(None, {"fast_domain."}) == ([], [])
