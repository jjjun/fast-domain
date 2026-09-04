"""Unit tests for auth normalization helpers."""

import pytest

from fast_domain.auth.normalization import (
    derive_display_name,
    is_admin_equivalent_role,
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
    normalize_email,
    normalize_role,
    normalize_tenant,
)


def test_normalize_display_name_trims_and_limits_length():
    assert normalize_display_name(f"  {'a' * 120}  ") == "a" * 100


def test_normalize_display_name_rejects_blank():
    with pytest.raises(ValueError):
        normalize_display_name("   ")


def test_derive_display_name_falls_back_to_email_local_part():
    assert derive_display_name("admin@example.com", "   ") == "admin"


def test_normalize_optional_profile_fields():
    assert normalize_avatar_url("  https://example.com/avatar.png  ") == "https://example.com/avatar.png"
    assert normalize_avatar_url("   ") is None
    assert normalize_bio(f"  {'b' * 1200}  ") == "b" * 1000
    assert normalize_bio("   ") is None


def test_normalize_role_trims_and_rejects_blank():
    assert normalize_role(" admin ") == "admin"
    with pytest.raises(ValueError):
        normalize_role("  ")


def test_normalize_tenant_trims_and_rejects_blank():
    assert normalize_tenant(" acme ") == "acme"
    with pytest.raises(ValueError):
        normalize_tenant("  ")


def test_normalize_email_trims_and_lowercases():
    assert normalize_email("  Foo@Example.com  ") == "foo@example.com"


def test_normalize_email_rejects_blank():
    with pytest.raises(ValueError):
        normalize_email("   ")


def test_is_admin_equivalent_role_matches_default_admin_role():
    assert is_admin_equivalent_role("super-admin", "super-admin") is True


def test_is_admin_equivalent_role_matches_builtin_admin_even_with_custom_default():
    assert is_admin_equivalent_role("admin", "super-admin") is True


def test_is_admin_equivalent_role_rejects_regular_role():
    assert is_admin_equivalent_role("user", "super-admin") is False
