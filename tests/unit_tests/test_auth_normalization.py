"""Unit tests for auth normalization helpers."""

import pytest

from fast_domain.auth.normalization import (
    derive_display_name,
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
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
