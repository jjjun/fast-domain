"""Normalization helpers for persisted auth user fields."""

from __future__ import annotations

import unicodedata
from typing import Optional

# Unicode general category "Cc" (control, e.g. a NUL byte) survives str.strip()
# because it is not whitespace, and can reach storage on any user-settable text
# field (fast-domain#388: display_name="Nul\x00Name", and a NUL byte in bio or
# avatar_url, previously reached storage verbatim).
#
# Category "Cf" (format, which includes the zero-width space/joiner/non-joiner
# and the BOM) is additionally rejected only for normalize_role and
# normalize_tenant: those values are compared for exact equality against
# "admin" and a configured tenant name, and an invisible Cf character defeats
# that comparison (fast-domain#388: role="admin\x00" or role="admin" + U+200B
# reach storage unchanged and step around the admin-equivalence gate in
# roles.is_admin_equivalent_role). display_name, bio, and avatar_url are free
# text that is never compared for authorization, and Cf includes U+200D ZERO
# WIDTH JOINER, which is used throughout multi-person and profession emoji
# sequences, so rejecting Cf there would reject ordinary input for no security
# benefit.
_DISALLOWED_IDENTIFIER_CATEGORIES = frozenset({"Cc", "Cf"})
_DISALLOWED_TEXT_CATEGORIES = frozenset({"Cc"})


def _reject_control_and_zero_width_characters(field_name: str, value: str) -> None:
    """Raise ``ValueError`` if ``value`` contains a control or zero-width character."""
    if any(unicodedata.category(char) in _DISALLOWED_IDENTIFIER_CATEGORIES for char in value):
        raise ValueError(f"{field_name} must not contain control or zero-width characters")


def _reject_control_characters(field_name: str, value: str) -> None:
    """Raise ``ValueError`` if ``value`` contains a control character."""
    if any(unicodedata.category(char) in _DISALLOWED_TEXT_CATEGORIES for char in value):
        raise ValueError(f"{field_name} must not contain control characters")


def normalize_display_name(display_name: str) -> str:
    """Normalize a display name before persistence."""
    normalized = display_name.strip()
    if not normalized:
        raise ValueError("display_name must not be blank")
    _reject_control_characters("display_name", normalized)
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
    if stripped:
        _reject_control_characters("avatar_url", stripped)
    return stripped if stripped else None


def normalize_bio(bio: Optional[str]) -> Optional[str]:
    """Normalize a profile bio before persistence."""
    if not isinstance(bio, str):
        return None
    stripped = bio.strip()
    if stripped:
        _reject_control_characters("bio", stripped)
    return stripped[:1000] if stripped else None


def normalize_role(role: str) -> str:
    """Normalize a role string before persistence."""
    normalized = role.strip()
    if not normalized:
        raise ValueError("role must not be blank")
    _reject_control_and_zero_width_characters("role", normalized)
    return normalized[:50]


def normalize_tenant(tenant: str) -> str:
    """Normalize a tenant string before persistence."""
    normalized = tenant.strip()
    if not normalized:
        raise ValueError("tenant must not be blank")
    _reject_control_and_zero_width_characters("tenant", normalized)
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
