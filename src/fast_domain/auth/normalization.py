"""Normalization helpers for persisted auth user fields."""

from __future__ import annotations

from typing import Optional


def normalize_display_name(display_name: str) -> str:
    """Normalize a display name before persistence."""
    normalized = display_name.strip()
    if not normalized:
        raise ValueError("display_name must not be blank")
    return normalized[:100]


def derive_display_name(email: str, display_name: Optional[str] = None) -> str:
    """Return an explicit display name or derive one from the email local part."""
    if display_name:
        try:
            return normalize_display_name(display_name)
        except ValueError:
            pass

    local_part = email.split("@", 1)[0].strip()
    if local_part:
        return local_part[:100]
    return "admin"


def normalize_avatar_url(avatar_url: Optional[str]) -> Optional[str]:
    """Normalize an avatar URL before persistence."""
    if not isinstance(avatar_url, str):
        return None
    stripped = avatar_url.strip()
    return stripped if stripped else None


def normalize_bio(bio: Optional[str]) -> Optional[str]:
    """Normalize a profile bio before persistence."""
    if not isinstance(bio, str):
        return None
    stripped = bio.strip()
    return stripped[:1000] if stripped else None


def normalize_role(role: str) -> str:
    """Normalize a role string before persistence."""
    normalized = role.strip()
    if not normalized:
        raise ValueError("role must not be blank")
    return normalized[:50]


def normalize_tenant(tenant: str) -> str:
    """Normalize a tenant string before persistence."""
    normalized = tenant.strip()
    if not normalized:
        raise ValueError("tenant must not be blank")
    return normalized[:50]


def normalize_email(email: str) -> str:
    """Normalize an email address before persistence or lookup."""
    normalized = email.strip().lower()
    if not normalized:
        raise ValueError("email must not be blank")
    return normalized


_PLATFORM_ADMIN_ROLE = "admin"


def is_admin_equivalent_role(role: str, default_admin_role: str | None) -> bool:
    """Return whether ``role`` is the platform admin role.

    Mirrors ``User.has_role(UserRole.ADMIN)`` without constructing a probe
    ``User``: a role is admin-equivalent when it matches the configured
    ``default_admin_role`` or the literal "admin" role value, which
    ``User.has_role``'s role hierarchy always ranks at the top regardless of
    ``default_admin_role``.
    """
    normalized_role = normalize_role(role)
    normalized_default_admin_role = (
        normalize_role(default_admin_role) if default_admin_role else _PLATFORM_ADMIN_ROLE
    )
    if normalized_role == normalized_default_admin_role:
        return True
    return normalized_role == _PLATFORM_ADMIN_ROLE
