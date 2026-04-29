"""Small persistence helpers for sync-style asset services."""

from __future__ import annotations

from collections.abc import Callable
from logging import Logger
from typing import Any, TypeVar

T = TypeVar("T")


def commit_and_return(
    session: Any,
    result: T,
    *,
    after_commit: Callable[[], None] | None = None,
) -> T:
    """Commit the current item update and return its result object."""
    session.commit()
    if after_commit is not None:
        after_commit()
    return result


def rollback_mark_failure_and_return(
    session: Any,
    exc: Exception,
    *,
    logger: Logger,
    log_message: str,
    log_args: tuple[Any, ...],
    mark_failure: Callable[[Exception], None],
    result_factory: Callable[[Exception], T],
    rollback_before_mark: bool = True,
) -> T:
    """Rollback a failed item, best-effort persist failure state, and return a result."""
    if rollback_before_mark:
        session.rollback()
    logger.error(log_message, *log_args)
    try:
        mark_failure(exc)
        session.commit()
    except Exception:
        session.rollback()
    return result_factory(exc)
