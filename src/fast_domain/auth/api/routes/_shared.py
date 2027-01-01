"""Shared helpers for auth API routes."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from sqlalchemy.exc import IntegrityError

from fast_domain.auth.config import AuthProductionConfigError
from fast_domain.auth.models import User
from fast_domain.auth.schemas import ManagedUserRead
from fast_domain.exceptions import is_unique_violation
from fast_domain.request_body_limit import BodyLimitedAPIRoute

AUTH_BODY_LIMIT_BYTES = 64 * 1024


class AuthBodyLimitedAPIRoute(BodyLimitedAPIRoute):
    """Route class of every auth route that reads a request body.

    These routes parse the body of an anonymous request, and their payloads are
    small, so they get a low cap for every content type. The overall cap is used
    when it is lower. It is read each time a route is built, which happens again
    when a router is included in an app.
    """

    @property
    def max_body_bytes(self) -> int:
        from fast_domain.config import config

        overall_cap = config.files.get_max_request_body_bytes()
        if overall_cap is None:
            return AUTH_BODY_LIMIT_BYTES
        return min(AUTH_BODY_LIMIT_BYTES, overall_cap)


def to_managed_user_read(user: User) -> ManagedUserRead:
    """Convert a managed user ORM object into the public admin response schema."""
    return ManagedUserRead.model_validate(user)


def raise_invalid_password(exc: InvalidPasswordException) -> None:
    """Raise the auth API HTTP error for invalid password validation failures."""
    reason = exc.reason or "Invalid password"
    raise HTTPException(status_code=400, detail=reason) from exc


@contextmanager
def map_user_create_errors(*, duplicate_detail: str) -> Iterator[None]:
    """Answer the errors of a user creation in the ``with`` block with ``400``.

    ``duplicate_detail`` is the detail for an account that already exists; the
    public register route and the admin route use different codes. Every other
    detail is the message of the error. An error that is not listed below
    leaves the block unchanged.
    """
    try:
        yield
    except UserAlreadyExists as exc:
        raise HTTPException(status_code=400, detail=duplicate_detail) from exc
    except IntegrityError as exc:
        # Concurrent creations of the same email can both pass the pre-insert
        # existence check and race to the DB uniqueness constraint; treat that
        # the same as UserAlreadyExists. Anything else (e.g. a NOT NULL or
        # foreign-key violation) is a genuine server-side fault, not a
        # duplicate user, so let it propagate.
        if not is_unique_violation(exc):
            raise
        raise HTTPException(status_code=400, detail=duplicate_detail) from exc
    except InvalidPasswordException as exc:
        raise_invalid_password(exc)
    except AuthProductionConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
