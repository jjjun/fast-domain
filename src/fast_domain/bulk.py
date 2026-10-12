"""Per-key bulk operations with isolated database savepoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Final, Literal, TypeVar

from repom.exceptions import is_unique_violation
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.exceptions import (
    ConflictError,
    DuplicateResourceError,
    ResourceNotFoundError,
    ValidationError,
)
from fast_domain.schemas import BulkOutcome, BulkResponse

K = TypeVar("K")
T = TypeVar("T")

DEFAULT_MAX_KEYS = 1000
UNCHANGED: Final = object()


def _materialize_keys(keys: Iterable[K], max_keys: int) -> list[K]:
    if not isinstance(max_keys, int) or isinstance(max_keys, bool) or max_keys < 0:
        raise ValidationError("max_keys must be a non-negative integer")

    materialized_keys = list(keys)
    if len(materialized_keys) > max_keys:
        raise ValidationError(f"Bulk operation accepts at most {max_keys} keys")
    return materialized_keys


def _error_outcome(key: K, error: Exception) -> BulkOutcome[K] | None:
    if isinstance(error, ResourceNotFoundError):
        code = "not_found"
        message = "Resource was not found."
    elif isinstance(error, ValidationError):
        code = "validation_error"
        message = "Input validation failed."
    elif isinstance(error, (ConflictError, DuplicateResourceError)):
        code = "conflict"
        message = "Operation conflicts with existing data or state."
    elif isinstance(error, IntegrityError) and is_unique_violation(error):
        code = "conflict"
        message = "Operation conflicts with existing data or state."
    else:
        return None

    return BulkOutcome(
        key=key,
        status="error",
        code=code,
        message=message,
    )


def _success_outcome(key: K, result: Any) -> BulkOutcome[K]:
    status: Literal["ok", "unchanged"] = "unchanged" if result is UNCHANGED else "ok"
    return BulkOutcome(key=key, status=status)


def run_bulk(
    session: Session,
    keys: Iterable[K],
    fn: Callable[[K], T],
    *,
    max_keys: int = DEFAULT_MAX_KEYS,
) -> list[BulkOutcome[K]]:
    """Run a synchronous operation for each key in its own savepoint."""
    materialized_keys = _materialize_keys(keys, max_keys)
    outcomes: list[BulkOutcome[K]] = []

    for key in materialized_keys:
        try:
            with session.begin_nested() as savepoint:
                result = fn(key)
                if result is UNCHANGED:
                    savepoint.rollback()
        except Exception as exc:
            outcome = _error_outcome(key, exc)
            if outcome is None:
                raise
            outcomes.append(outcome)
        else:
            outcomes.append(_success_outcome(key, result))

    return outcomes


async def run_bulk_async(
    session: AsyncSession,
    keys: Iterable[K],
    fn: Callable[[K], Awaitable[T]],
    *,
    max_keys: int = DEFAULT_MAX_KEYS,
) -> list[BulkOutcome[K]]:
    """Run an asynchronous operation for each key in its own savepoint."""
    materialized_keys = _materialize_keys(keys, max_keys)
    outcomes: list[BulkOutcome[K]] = []

    for key in materialized_keys:
        try:
            async with session.begin_nested() as savepoint:
                result = await fn(key)
                if result is UNCHANGED:
                    await savepoint.rollback()
        except Exception as exc:
            outcome = _error_outcome(key, exc)
            if outcome is None:
                raise
            outcomes.append(outcome)
        else:
            outcomes.append(_success_outcome(key, result))

    return outcomes


__all__ = [
    "BulkOutcome",
    "BulkResponse",
    "DEFAULT_MAX_KEYS",
    "UNCHANGED",
    "run_bulk",
    "run_bulk_async",
]
