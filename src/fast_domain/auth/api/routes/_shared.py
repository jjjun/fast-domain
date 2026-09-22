"""Shared helpers for auth API routes."""

from __future__ import annotations

from fastapi import HTTPException
from fastapi_users.exceptions import InvalidPasswordException

from fast_domain.auth.models import User
from fast_domain.auth.schemas import ManagedUserRead

# Canonical home: fast_domain.exceptions. Kept for compatibility.
from fast_domain.exceptions import is_unique_violation as is_unique_violation


def to_managed_user_read(user: User) -> ManagedUserRead:
    """Convert a managed user ORM object into the public admin response schema."""
    return ManagedUserRead.model_validate(user)


def raise_invalid_password(exc: InvalidPasswordException) -> None:
    """Raise the auth API HTTP error for invalid password validation failures."""
    reason = exc.reason or "Invalid password"
    raise HTTPException(status_code=400, detail=reason) from exc
