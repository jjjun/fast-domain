from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Awaitable, Callable

ArqCoroutine = Callable[..., Awaitable[object]]
SecondsTimedelta = int | float | timedelta


@dataclass(frozen=True)
class JobDefinition:
    func: ArqCoroutine
    name: str
    timeout: SecondsTimedelta | None = None
    max_tries: int | None = None
    scheduled_origin: bool = False
    invoke_task_name: str | None = None


@dataclass(frozen=True)
class CronDefinition:
    func: ArqCoroutine
    name: str
    hour: int | set[int] | None = None
    minute: int | set[int] | None = None
    timeout: SecondsTimedelta | None = None
    max_tries: int | None = None
    invoke_task_name: str | None = None
