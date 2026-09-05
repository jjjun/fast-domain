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


def is_admin_equivalent_role(role: str, default_admin_role: str | None) -> bool:
    """Return whether ``role`` is the platform admin role.

    Moved to ``fast_domain.auth.roles``; re-exported here (as a thin wrapper,
    not a plain import, to avoid a circular import with ``roles.py`` which
    itself depends on ``normalize_role`` above) for existing call sites.
    """
    from fast_domain.auth.roles import (
        is_admin_equivalent_role as _is_admin_equivalent_role,
    )

    return _is_admin_equivalent_role(role, default_admin_role)
