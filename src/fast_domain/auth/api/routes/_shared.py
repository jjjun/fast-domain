"""Shared helpers for auth API routes."""

from __future__ import annotations

from fastapi import HTTPException
from fastapi_users.exceptions import InvalidPasswordException
from sqlalchemy.exc import IntegrityError

from fast_domain.auth.models import User
from fast_domain.auth.schemas import ManagedUserRead


def to_managed_user_read(user: User) -> ManagedUserRead:
    """Convert a managed user ORM object into the public admin response schema."""
    return ManagedUserRead.model_validate(user)


def raise_invalid_password(exc: InvalidPasswordException) -> None:
    """Raise the auth API HTTP error for invalid password validation failures."""
    reason = exc.reason or "Invalid password"
    raise HTTPException(status_code=400, detail=reason) from exc


def is_unique_violation(exc: IntegrityError) -> bool:
    """Return True if an IntegrityError is a uniqueness violation.

    An IntegrityError also covers NOT NULL and foreign-key violations, which are
    unrelated failures that should propagate rather than being reported to the
    caller as "user already exists". SQLite ("UNIQUE constraint failed: ...") and
    PostgreSQL ("duplicate key value violates unique constraint ...") both surface
    a uniqueness violation via this substring on the wrapped DBAPI error.
    """
    return "unique constraint" in str(exc.orig or exc).lower()
