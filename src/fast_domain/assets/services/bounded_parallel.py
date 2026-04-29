"""Bounded parallel helpers for external I/O in asset maintenance tasks."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")
R = TypeVar("R")


@dataclass(frozen=True)
class ParallelOutcome(Generic[R]):
    value: R | None = None
    error: Exception | None = None


def normalize_parallelism(value: int | None) -> int:
    if value is None:
        return 1
    return max(1, int(value))


def run_bounded_in_order(
    items: Sequence[T],
    worker: Callable[[T], R],
    *,
    max_workers: int,
) -> list[ParallelOutcome[R]]:
    """Run external I/O work concurrently while preserving input order."""
    resolved_workers = normalize_parallelism(max_workers)
    if resolved_workers == 1 or len(items) <= 1:
        return [_run_one(item, worker) for item in items]

    outcomes: list[ParallelOutcome[R] | None] = [None] * len(items)
    with ThreadPoolExecutor(max_workers=resolved_workers) as executor:
        futures = {
            executor.submit(worker, item): index
            for index, item in enumerate(items)
        }
        for future in as_completed(futures):
            index = futures[future]
            try:
                outcomes[index] = ParallelOutcome(value=future.result())
            except Exception as exc:
                outcomes[index] = ParallelOutcome(error=exc)

    return [outcome for outcome in outcomes if outcome is not None]


def _run_one(item: T, worker: Callable[[T], R]) -> ParallelOutcome[R]:
    try:
        return ParallelOutcome(value=worker(item))
    except Exception as exc:
        return ParallelOutcome(error=exc)
