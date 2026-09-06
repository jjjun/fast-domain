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


@pytest.mark.parametrize("suffix", ["\x00", "\u200b"])
def test_normalize_role_rejects_control_and_zero_width_characters(suffix):
    with pytest.raises(ValueError):
        normalize_role(f"admin{suffix}")


def test_normalize_tenant_trims_and_rejects_blank():
    assert normalize_tenant(" acme ") == "acme"
    with pytest.raises(ValueError):
        normalize_tenant("  ")


@pytest.mark.parametrize("suffix", ["\x00", "\u200b"])
def test_normalize_tenant_rejects_control_and_zero_width_characters(suffix):
    with pytest.raises(ValueError):
        normalize_tenant(f"acme{suffix}")


def test_normalize_display_name_rejects_control_characters():
    with pytest.raises(ValueError):
        normalize_display_name("Nul\x00Name")


def test_normalize_display_name_accepts_zero_width_joiner_emoji():
    man_technologist = "\U0001f468\u200d\U0001f4bb"
    assert normalize_display_name(f"Alice {man_technologist}") == f"Alice {man_technologist}"


def test_normalize_bio_rejects_control_characters():
    with pytest.raises(ValueError):
        normalize_bio("Hello\x00World")


def test_normalize_avatar_url_rejects_control_characters():
    with pytest.raises(ValueError):
        normalize_avatar_url("https://x.test/a\x00.png")


def test_normalize_role_still_accepts_nbsp_after_strip():
    assert normalize_role("admin\xa0") == "admin"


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
