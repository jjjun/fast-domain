"""Parse and summarize arq worker lifecycle log lines."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from invoke import Task

from fast_domain.arq.worker_registry import WorkerRegistry

WorkerLifecycle = Literal["start", "completion", "failure", "retry", "abort"]
InvokeJobKind = Literal[
    "api",
    "cron",
    "random",
    "random_planner",
    "native",
    "native_cron",
]

_CLOCK_RE = re.compile(r"\d{2}:\d{2}:\d{2}:\s*")
# Matched at an explicit position after a clock, so no leading "^" here.
_LIFECYCLE_RE = re.compile(
    r"\s*\d+(?:\.\d+)?s\s+(?P<marker>[→←!↻⊘])\s+(?P<body>.*)$"
)
# Restrict job refs so matching stays linear on untrusted lines.
_COMPLETION_RE = re.compile(r"(?P<job_ref>[^\s()]+) ●(?: .*)?")
_MAX_RETRIES_RE = re.compile(r"^(?P<job_ref>[^\s()]+) max retries \d+ exceeded$")
_FAILURE_RE = re.compile(
    r"^(?P<job_ref>[^\s()]+) failed, (?P<exception_type>[^:]+):(?: ?.*)?$"
)
_RETRY_RE = re.compile(
    r"^(?P<job_ref>[^\s()]+) retrying job in \d+(?:\.\d+)?s$"
)
_START_RE = re.compile(r"^(?P<job_ref>[^\s()]+)\(.*\)(?: try=\d+)?(?: delayed=.*)?$")


@dataclass(frozen=True)
class WorkerLogEvent:
    lifecycle: WorkerLifecycle
    job_ref: str
    exception_type: str | None
    max_retries_exceeded: bool


@dataclass(frozen=True)
class InvokeJobRef:
    kind: InvokeJobKind
    task_name: str


@dataclass(frozen=True)
class WorkerTaskCounts:
    task_name: str
    starts: int
    completions: int
    failures: int
    skipped: int
    retries: int
    aborts: int
    invoke_subprocess_failed: bool
    kind: Literal["invoke", "native"] = "invoke"


def parse_worker_log_line(line: str) -> WorkerLogEvent | None:
    """Parse one arq 0.28 worker log line, allowing a prefix before its clock.

    Every clock-shaped match is tried, so a journald or file prefix that itself
    contains one does not hide the worker's own clock. Trailing whitespace,
    including a CRLF line ending, is ignored.
    """
    for clock_match in _CLOCK_RE.finditer(line):
        lifecycle_match = _LIFECYCLE_RE.match(line, clock_match.end())
        if lifecycle_match is not None:
            return _parse_lifecycle_body(
                lifecycle_match.group("marker"),
                lifecycle_match.group("body").rstrip(),
            )
    return None


def _parse_lifecycle_body(marker: str, body: str) -> WorkerLogEvent | None:
    if marker == "→":
        match = _START_RE.fullmatch(body)
        if match is None:
            return None
        return WorkerLogEvent("start", match.group("job_ref"), None, False)

    if marker == "←":
        # arq logs "<ref> ● <result>"; the result is empty for None results.
        match = _COMPLETION_RE.fullmatch(body)
        if match is None:
            return None
        return WorkerLogEvent("completion", match.group("job_ref"), None, False)

    if marker == "!":
        match = _MAX_RETRIES_RE.fullmatch(body)
        if match is not None:
            return WorkerLogEvent("failure", match.group("job_ref"), None, True)

        match = _FAILURE_RE.fullmatch(body)
        if match is None:
            return None
        return WorkerLogEvent(
            "failure",
            match.group("job_ref"),
            match.group("exception_type"),
            False,
        )

    if marker == "↻":
        if body.endswith(" cancelled, will be run again"):
            job_ref = body[: -len(" cancelled, will be run again")]
        else:
            match = _RETRY_RE.fullmatch(body)
            if match is None:
                return None
            job_ref = match.group("job_ref")
        if not job_ref:
            return None
        return WorkerLogEvent("retry", job_ref, None, False)

    if marker == "⊘":
        for suffix in (" aborted before start", " aborted"):
            if body.endswith(suffix):
                job_ref = body[: -len(suffix)]
                if job_ref:
                    return WorkerLogEvent("abort", job_ref, None, False)
                return None

    return None


class InvokeJobRefResolver:
    """Resolve arq worker refs to registered invoke task names."""

    def __init__(
        self,
        *,
        api_task_names: set[str],
        cron_task_names: dict[str, str],
        random_task_names: set[str],
        api_job_name_prefix: str,
        random_job_name_prefix: str,
        random_planner_name_prefix: str,
        registered_job_refs: dict[str, InvokeJobRef] | None = None,
        registered_cron_refs: dict[str, InvokeJobRef] | None = None,
    ) -> None:
        self._api_task_names = api_task_names
        self._cron_task_names = cron_task_names
        self._random_task_names = random_task_names
        self._api_job_name_prefix = api_job_name_prefix
        self._random_job_name_prefix = random_job_name_prefix
        self._random_planner_name_prefix = random_planner_name_prefix
        self._registered_job_refs = registered_job_refs
        self._registered_cron_refs = registered_cron_refs
        self._max_registered_job_name_length = max(
            map(len, registered_job_refs or ()),
            default=0,
        )

    @classmethod
    def from_tasks(
        cls,
        tasks: Iterable[tuple[str, Task]],
    ) -> InvokeJobRefResolver:
        from fast_domain.arq.invoke_bridge import (
            JOB_NAME_PREFIX,
            RANDOM_JOB_NAME_PREFIX,
            RANDOM_PLANNER_NAME_PREFIX,
            get_invoke_cron_job_name,
        )

        api_task_names = set()
        cron_task_names = {}
        random_task_names = set()

        for task_name, task_obj in tasks:
            if getattr(task_obj, "api_enabled", False):
                api_task_names.add(task_name)

            arq_cron = getattr(task_obj, "arq_cron", None)
            if arq_cron:
                cron_name = get_invoke_cron_job_name(task_name, arq_cron)
                cron_task_names[cron_name] = task_name

            if getattr(task_obj, "arq_random", None):
                random_task_names.add(task_name)

        return cls(
            api_task_names=api_task_names,
            cron_task_names=cron_task_names,
            random_task_names=random_task_names,
            api_job_name_prefix=JOB_NAME_PREFIX,
            random_job_name_prefix=RANDOM_JOB_NAME_PREFIX,
            random_planner_name_prefix=RANDOM_PLANNER_NAME_PREFIX,
        )

    @classmethod
    def from_registry(cls, registry: WorkerRegistry) -> InvokeJobRefResolver:
        from fast_domain.arq.invoke_bridge import (
            JOB_NAME_PREFIX,
            RANDOM_JOB_NAME_PREFIX,
            RANDOM_PLANNER_NAME_PREFIX,
        )

        registered_job_refs = {}
        for job in registry.jobs:
            if job.invoke_task_name is None:
                registered_job_refs[job.name] = InvokeJobRef("native", job.name)
            elif job.name.startswith(RANDOM_JOB_NAME_PREFIX):
                registered_job_refs[job.name] = InvokeJobRef(
                    "random",
                    job.invoke_task_name,
                )
            else:
                registered_job_refs[job.name] = InvokeJobRef(
                    "api",
                    job.invoke_task_name,
                )

        registered_cron_refs = {}
        for cron in registry.cron_jobs:
            if cron.invoke_task_name is None:
                registered_cron_refs[cron.name] = InvokeJobRef("native_cron", cron.name)
            elif cron.name.startswith(RANDOM_PLANNER_NAME_PREFIX):
                registered_cron_refs[cron.name] = InvokeJobRef(
                    "random_planner",
                    cron.invoke_task_name,
                )
            else:
                registered_cron_refs[cron.name] = InvokeJobRef(
                    "cron",
                    cron.invoke_task_name,
                )

        return cls(
            api_task_names=set(),
            cron_task_names={},
            random_task_names=set(),
            api_job_name_prefix=JOB_NAME_PREFIX,
            random_job_name_prefix=RANDOM_JOB_NAME_PREFIX,
            random_planner_name_prefix=RANDOM_PLANNER_NAME_PREFIX,
            registered_job_refs=registered_job_refs,
            registered_cron_refs=registered_cron_refs,
        )

    def resolve(self, job_ref: str) -> InvokeJobRef | None:
        if self._registered_job_refs is not None:
            cron_ref = self._registered_cron_refs.get(job_ref)
            if cron_ref is not None:
                return cron_ref

            # Job refs are "<job_id>:<registered name>". Scanning the colons
            # left to right tries the longest suffix first, so the first hit
            # is the longest registered name, with one dict lookup per colon.
            # A suffix longer than the longest registered name cannot match,
            # so the scan starts at the first colon that leaves a candidate
            # suffix of at most that length. This keeps the cost independent
            # of the reference length.
            colon_index = job_ref.find(
                ":",
                max(len(job_ref) - self._max_registered_job_name_length - 1, 0),
            )
            while colon_index != -1:
                registered_ref = self._registered_job_refs.get(
                    job_ref[colon_index + 1 :]
                )
                if registered_ref is not None:
                    return registered_ref
                colon_index = job_ref.find(":", colon_index + 1)
            return None

        api_marker = f":{self._api_job_name_prefix}"
        marker_index = job_ref.rfind(api_marker)
        if marker_index > 0:
            task_name = job_ref[marker_index + len(api_marker) :]
            if task_name in self._api_task_names:
                return InvokeJobRef("api", task_name)

        random_marker_index = job_ref.rfind(self._random_job_name_prefix)
        if random_marker_index == 0:
            task_name = job_ref[len(self._random_job_name_prefix) :]
            if task_name in self._random_task_names:
                return InvokeJobRef("random", task_name)
        elif (
            random_marker_index > 0
            and job_ref[random_marker_index - 1] == ":"
        ):
            task_name = job_ref[
                random_marker_index + len(self._random_job_name_prefix) :
            ]
            deferred_job_id = job_ref[: random_marker_index - 1]
            if task_name in self._random_task_names and deferred_job_id.startswith(
                f"{task_name}:"
            ):
                window_and_index = deferred_job_id[len(task_name) + 1 :]
                window_key, separator, index = window_and_index.rpartition(":")
                if separator and window_key and index.isdecimal():
                    return InvokeJobRef("random", task_name)

        planner_prefix = self._random_planner_name_prefix
        if job_ref.startswith(planner_prefix):
            task_name = job_ref[len(planner_prefix) :]
            if task_name in self._random_task_names:
                return InvokeJobRef("random_planner", task_name)

        cron_task_name = self._cron_task_names.get(job_ref)
        if cron_task_name is not None:
            return InvokeJobRef("cron", cron_task_name)

        return None


def _exception_names(exception_types: Iterable[type[BaseException]]) -> frozenset[str]:
    names = set()
    pending = list(exception_types)

    while pending:
        exception_type = pending.pop()
        if exception_type.__name__ in names:
            continue
        names.add(exception_type.__name__)
        pending.extend(exception_type.__subclasses__())

    return frozenset(names)


def summarize_worker_lifecycle(
    lines: Iterable[str],
    resolver: InvokeJobRefResolver,
) -> list[WorkerTaskCounts]:
    """Summarize lifecycle events for registered invoke tasks in log lines."""
    from fast_domain.invoke.duplicate_guard import (
        TaskAlreadyRunningError,
        TaskResourceBusyError,
    )
    from fast_domain.invoke.subprocess_runner import InvokeSubprocessError

    skipped_exception_names = _exception_names(
        (TaskAlreadyRunningError, TaskResourceBusyError)
    )
    counts_by_task: dict[tuple[str, str], dict[str, int | bool]] = {}

    for line in lines:
        event = parse_worker_log_line(line)
        if event is None:
            continue

        job_ref = resolver.resolve(event.job_ref)
        if job_ref is None or job_ref.kind == "random_planner":
            continue

        kind = (
            "native"
            if job_ref.kind in ("native", "native_cron")
            else "invoke"
        )
        counts = counts_by_task.setdefault(
            (job_ref.task_name, kind),
            {
                "starts": 0,
                "completions": 0,
                "failures": 0,
                "skipped": 0,
                "retries": 0,
                "aborts": 0,
                "invoke_subprocess_failed": False,
            },
        )

        if event.lifecycle == "start":
            counts["starts"] += 1
        elif event.lifecycle == "completion":
            counts["completions"] += 1
        elif event.lifecycle == "failure":
            if (
                not event.max_retries_exceeded
                and event.exception_type in skipped_exception_names
            ):
                counts["skipped"] += 1
            else:
                counts["failures"] += 1
            if event.exception_type == InvokeSubprocessError.__name__:
                counts["invoke_subprocess_failed"] = True
        elif event.lifecycle == "retry":
            counts["retries"] += 1
        elif event.lifecycle == "abort":
            counts["aborts"] += 1

    return [
        WorkerTaskCounts(task_name=task_name, kind=kind, **task_counts)
        for (task_name, kind), task_counts in sorted(counts_by_task.items())
    ]
