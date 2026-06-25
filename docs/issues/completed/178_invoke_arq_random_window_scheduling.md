---
id: 178
status: completed
priority: medium
created: 2026-06-25
completed: 2026-06-25
stage: done
title: Add random N-times-per-window scheduling for invoke tasks
---

# Issue #178: Add random N-times-per-window scheduling for invoke tasks

## Problem

invoke tasks can declare a fixed schedule through the `arq_cron` decorator
metadata (for example `arq_cron={"hour": 12, "minute": 6}`), which maps directly
to an arq `cron()` registration that fires at fixed `hour`/`minute` values.

There is no way to express "run this task N times at random moments inside a
window" (for example "run 5 times at random times per day"). arq 0.28.0 `cron()`
only accepts fixed `month/day/weekday/hour/minute/second` values and has no
jitter or randomization parameter, so this cannot be expressed with the current
`arq_cron` metadata at all.

We want a declarative way, on the task decorator, to scatter N executions across
a window at random times, without occupying a worker slot while waiting.

## Proposed Solution

Introduce a new, separate decorator metadata key `arq_random` that is distinct
from `arq_cron`. Mixing random runs into `arq_cron` is rejected because the
`hour`/`minute` in `arq_cron` mean "when the task itself runs", whereas the
random scheme needs to express "when the planner runs" plus "how the runs are
scattered" -- conflating them is confusing.

Scheduling mechanism (planner + deferred jobs):

1. `arq_random` auto-generates a single planner cron that fires once at the
   start of each window (for `window="1d"`, daily at 00:00 UTC).
2. When the planner runs, it computes N random offsets inside the window and
   enqueues N deferred jobs via `ArqRedis.enqueue_job(..., _defer_by=<seconds>)`.
3. Each deferred job waits in the arq Redis sorted set (not in a worker slot)
   until its fire time, then executes the task body through the existing
   `execute_task_object` path with `tracking_mode="task"`.

This reuses the deferred-job capability already available in arq
(`_defer_by` / `_defer_until` were confirmed present in 0.28.0) and keeps the
"do not block a worker while waiting" property that the sleep-based jitter
approach would violate.

### Decorator surface (MVP)

```python
@task(track=True, arq_random={"runs": 5, "window": "1d"})
def crawl_feed(c):
    """Crawl the feed."""
    ...
```

- `runs` (int, required): number of executions per window.
- `window` (str, required): window length and planner period. MVP supports a
  small human-readable form such as `"1d"` and `"12h"`. The window start is also
  the planner fire time.

### Agreed design decisions

- Key name: `arq_random` (new key, not an `arq_cron` extension).
- MVP keys: `runs` and `window` only.
- `window` is a human-readable string (`"1d"`, `"12h"`); a tiny parser is added.
- All time math is UTC-fixed, consistent with the existing
  `datetime.now(timezone.utc)` usage in the codebase.
- `arq_random` and `arq_cron` are mutually exclusive on the same task; declaring
  both raises `TypeError` at decoration time (same style as the existing
  `_normalize_arq_cron` validation).
- Idempotent deferred job ids of the form `f"{task_name}:{window_key}:{i}"` so a
  double-firing planner (worker restart / `run_at_startup`) does not schedule
  2N jobs (arq dedups by job id).
- TaskLog rows for the scattered runs are created at fire time, not at plan
  time, so the task list is not polluted by N rows stuck in `queued` for hours.

### Deferred to a follow-up phase (not in MVP)

- `active_hours` (for example `[9, 21]`): restrict the random draw to a band.
- `min_gap` (for example `"30m"`): enforce a minimum spacing between runs to
  reduce near-simultaneous firing.
- Ranged `runs` (for example `[3, 7]`): randomize the count itself.

Record these in the issue and the guide as planned extensions; do not implement
them in this issue.

## Impact

- `src/fast_domain/invoke/decorators.py`: new `arq_random` parameter,
  `_normalize_arq_random` whitelist validator, mutual-exclusion check against
  `arq_cron`, and `task_obj.arq_random` attribute assignment.
- `src/fast_domain/arq/invoke_bridge.py`: new
  `register_invoke_task_random(...)` that builds the planner cron and the
  deferred-execution job for each `arq_random` task; planner body that draws N
  offsets and enqueues deferred jobs with idempotent ids.
- `src/fast_domain/arq/worker_builder.py`: call the new registration alongside
  `register_invoke_task_crons` / `register_invoke_task_jobs` in
  `build_registry`.
- `src/fast_domain/arq/worker_registry.py` and
  `src/fast_domain/arq/worker_definitions.py`: extend only if the planner cron
  or deferred job cannot be expressed with the existing `cron()` / `job()`
  registration surface.
- A small window-string parser helper (for example
  `src/fast_domain/invoke/schedule.py` or a private helper) converting `"1d"` /
  `"12h"` to seconds.
- `src/fast_domain/invoke/registry.py`: optionally surface `arq_random` presence
  in `TaskMetadata` so listing/tooling can show that a task is randomly
  scheduled (low priority; keep out of scope if it complicates the frozen
  snapshot).

## Implementation Plan

1. Add `_normalize_arq_random(arq_random)` in `decorators.py` with a key
   whitelist (`{"runs", "window"}` for MVP), type checks (`runs` positive int,
   `window` parseable), and raise `TypeError` on unknown keys -- mirroring
   `_normalize_arq_cron`.
2. In `task(...)`, accept `arq_random`, reject simultaneous `arq_cron` +
   `arq_random` with `TypeError`, and set `task_obj.arq_random`.
3. Add a window-string parser that converts `"1d"`/`"12h"` to integer seconds,
   with clear errors for unsupported forms.
4. In `invoke_bridge.py`, add `register_invoke_task_random(registry, tasks=...)`:
   - for each task with `arq_random`, register a deferred-execution arq job
     (reusing `execute_task_object`, `tracking_mode="task"`,
     `require_api_enabled=False`) so the planner has a job name to enqueue;
   - register a planner cron at the window start that, on each run, computes N
     random offsets within the window, then enqueues N deferred jobs via
     `enqueue_job(..., _defer_by=offset, _job_id=f"{task}:{window_key}:{i}")`.
5. Wire `register_invoke_task_random(...)` into `build_registry` in
   `worker_builder.py`.
6. Ensure UTC-only datetime math and tz-aware timestamps throughout.
7. Make randomness seedable/injectable so unit tests can assert deterministic
   offset generation.

## Test Plan

- Unit (`decorators`): `_normalize_arq_random` accepts valid input, rejects
  unknown keys, rejects non-positive `runs`, rejects unparseable `window`; and
  declaring both `arq_cron` and `arq_random` raises `TypeError`.
- Unit (window parser): `"1d"` -> 86400, `"12h"` -> 43200, invalid -> error.
- Unit (planner): with a seeded RNG, the planner produces exactly N offsets, all
  within `[0, window_seconds)`, and the deferred job ids are the expected
  idempotent strings.
- Integration (bridge): with a mocked arq redis, the planner calls
  `enqueue_job` N times with `_defer_by` set and distinct idempotent ids; a
  re-run of the planner for the same window does not increase the scheduled
  count (id dedup).
- Registry/worker build: a task declaring `arq_random` registers a planner cron
  and a deferred job without breaking existing `arq_cron` registration.
- Follow `docs/guides/testing/README.md` for test placement and selection.

## Documentation Plan

- `docs/guides/invoke/README.md`: add an `arq_random` subsection next to the
  existing cron docs, with the `{"runs": 5, "window": "1d"}` example, an
  explanation of the planner + deferred-job mechanism, the UTC and
  mutual-exclusion rules, and a "planned extensions" note for `active_hours` /
  `min_gap` / ranged `runs`.
- `docs/guides/invoke/configuration.md` (if it documents schedule metadata):
  add `arq_random` and its keys.
- `src/fast_domain/invoke/decorators.py` docstring: document the `arq_random`
  parameter alongside `arq_cron` / `arq_job`.
- Cross-link this issue from the invoke guide "Related Issue" list, matching the
  existing pattern in `docs/guides/invoke/README.md`.
- Note the operational caveats from the design discussion in the guide:
  scheduled jobs live in Redis (require Redis persistence to survive restart),
  the planner is a single point of failure for a window, and random times can
  fire close together (relevant once concurrency-sensitive tasks use this).

## Related Resources

- `src/fast_domain/invoke/decorators.py` (`_normalize_arq_cron`, `task`)
- `src/fast_domain/arq/invoke_bridge.py` (`register_invoke_task_crons`,
  `register_invoke_task_jobs`)
- `src/fast_domain/arq/worker_builder.py` (`build_registry`)
- `src/fast_domain/invoke/tasks/ops.py` (`cleanup_task_logs` cron example)
- `docs/guides/invoke/README.md`
- arq 0.28.0 `ArqRedis.enqueue_job(_defer_by, _defer_until)` and `cron()`

## Handoff

- Summary: Implemented by codex via issuekit implement.

## Review Feedback

- Code and tests are accepted: all 9 source/test changes look correct, 61 unit tests pass, and the planner/deferred-job + idempotent job_id design matches the issue. The decorator docstring update is present. One scope item from the Documentation Plan is missing and must be completed before approval.

Required (docs only, no code changes expected):
1. docs/guides/invoke/README.md: add an `arq_random` subsection next to the existing cron docs. Include: the `@task(track=True, arq_random={"runs": 5, "window": "1d"})` example; the planner-cron + deferred-job (`_defer_by`) mechanism; that window math is UTC-fixed; that `arq_random` and `arq_cron` are mutually exclusive (TypeError at decoration); supported window forms (note the implementation also accepts hour windows that evenly divide 24h, e.g. "12h"/"6h", not only "1d"); and a "planned extensions" note for `active_hours` / `min_gap` / ranged `runs`.
2. docs/guides/invoke/README.md: add Issue #178 to the "Related Issue" list, matching the existing entry pattern.
3. docs/guides/invoke/README.md: note the operational caveats from the design discussion -- scheduled jobs live in Redis (require Redis persistence to survive restart), the planner is a single point of failure for a window, and random draws can fire close together (relevant for concurrency-sensitive tasks).
4. If docs/guides/invoke/configuration.md documents schedule metadata, add `arq_random` and its keys there too; skip only if that file does not cover schedule metadata.

Keep wording UTF-8 Japanese-consistent with the surrounding guide (the guide is Japanese; the issue files stay ASCII). Do not change source code unless a doc example reveals an actual bug. Re-submit for review when docs are added.

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-25

## Completion Notes

- Approved by claude.
- Verification: `uv run pytest tests/unit_tests/invoke/ tests/unit_tests/arq/ -q (185 passed); issuekit validate (176 files, 0 warnings). Code matches the design: arq_random decorator metadata with mutual-exclusion vs arq_cron, planner cron + deferred-job scheduling via enqueue_job(_defer_by) with idempotent job ids, UTC-fixed window math, seedable RNG. schedule.py also supports hour windows dividing 24h. Documentation Plan completed: docs/guides/invoke/README.md arq_random section + operational caveats + Issue #178 cross-link, and docs/guides/invoke/configuration.md schedule metadata section.`
