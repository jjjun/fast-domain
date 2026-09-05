"""Role hierarchy shared by ``User.has_role`` and ``StreamAuthUser.has_role``."""

from __future__ import annotations

from fast_domain.auth.normalization import normalize_role

ROLE_RANK: dict[str, int] = {
    "admin": 2,
    "user": 1,
}


def role_satisfies(user_role: str, required_role: str) -> bool:
    """Return whether ``user_role`` meets or exceeds ``required_role`` in ``ROLE_RANK``.

    A role absent from ``ROLE_RANK`` ranks below every known role: an unknown
    ``user_role`` never satisfies a known ``required_role``, and an unknown
    ``required_role`` is never satisfied by any ``user_role``.
    """
    user_level = ROLE_RANK.get(user_role, 0)
    required_level = ROLE_RANK.get(required_role, 999)
    return user_level >= required_level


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


__all__ = ["ROLE_RANK", "is_admin_equivalent_role", "role_satisfies"]
