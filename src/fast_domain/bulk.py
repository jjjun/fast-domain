"""Per-key bulk operations with isolated database savepoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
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


class BulkKeyError(Exception):
    """An operation error whose public code and message are service-defined."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(code if message is None else message)
        self.code = code
        self.message = message


def _materialize_keys(keys: Iterable[K], max_keys: int) -> list[K]:
    if not isinstance(max_keys, int) or isinstance(max_keys, bool) or max_keys < 0:
        raise ValidationError("max_keys must be a non-negative integer")

    materialized_keys = list(keys)
    if len(materialized_keys) > max_keys:
        raise ValidationError(f"Bulk operation accepts at most {max_keys} keys")
    return list(dict.fromkeys(materialized_keys))


def _error_outcome(key: K, error: Exception) -> BulkOutcome[K, Any] | None:
    if isinstance(error, BulkKeyError):
        code = error.code
        message = error.message
    elif isinstance(error, ResourceNotFoundError):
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


def _success_outcome(key: K, result: Any) -> BulkOutcome[K, Any]:
    status: Literal["ok", "unchanged"] = "unchanged" if result is UNCHANGED else "ok"
    return BulkOutcome(key=key, status=status)


def _attach_rows(
    outcomes: list[BulkOutcome[K, Any]],
    build_rows: Callable[[list[K]], Mapping[K, Any]] | None,
) -> list[BulkOutcome[K, Any]]:
    if build_rows is None:
        return outcomes

    completed_keys = [outcome.key for outcome in outcomes if outcome.status != "error"]
    rows = build_rows(completed_keys)
    for outcome in outcomes:
        if outcome.status != "error":
            outcome.row = rows.get(outcome.key)
    return outcomes


def run_bulk(
    session: Session,
    keys: Iterable[K],
    fn: Callable[[K], T],
    *,
    max_keys: int = DEFAULT_MAX_KEYS,
    build_rows: Callable[[list[K]], Mapping[K, Any]] | None = None,
) -> list[BulkOutcome[K, Any]]:
    """Run a synchronous operation for each key in its own savepoint."""
    materialized_keys = _materialize_keys(keys, max_keys)
    outcomes: list[BulkOutcome[K, Any]] = []

    for key in materialized_keys:
        try:
            with session.begin_nested():
                result = fn(key)
        except Exception as exc:
            outcome = _error_outcome(key, exc)
            if outcome is None:
                raise
            outcomes.append(outcome)
        else:
            outcomes.append(_success_outcome(key, result))

    return _attach_rows(outcomes, build_rows)


async def run_bulk_async(
    session: Session | AsyncSession,
    keys: Iterable[K],
    fn: Callable[[K], Awaitable[T]],
    *,
    max_keys: int = DEFAULT_MAX_KEYS,
    build_rows: Callable[[list[K]], Mapping[K, Any]] | None = None,
) -> list[BulkOutcome[K, Any]]:
    """Run an asynchronous operation for each key in its own savepoint."""
    materialized_keys = _materialize_keys(keys, max_keys)
    outcomes: list[BulkOutcome[K, Any]] = []

    for key in materialized_keys:
        try:
            if isinstance(session, AsyncSession):
                async with session.begin_nested():
                    result = await fn(key)
            else:
                with session.begin_nested():
                    result = await fn(key)
        except Exception as exc:
            outcome = _error_outcome(key, exc)
            if outcome is None:
                raise
            outcomes.append(outcome)
        else:
            outcomes.append(_success_outcome(key, result))

    return _attach_rows(outcomes, build_rows)


__all__ = [
    "BulkKeyError",
    "BulkOutcome",
    "BulkResponse",
    "DEFAULT_MAX_KEYS",
    "UNCHANGED",
    "run_bulk",
    "run_bulk_async",
]
