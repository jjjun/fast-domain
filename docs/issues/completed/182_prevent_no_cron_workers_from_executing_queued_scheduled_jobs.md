---
id: 182
status: completed
priority: high
created: 2026-06-27
completed: 2026-06-27
stage: done
origin: mine-py#0@5cbd64d4
title: Prevent no-cron workers from executing queued scheduled jobs
---

# Issue #182: Prevent no-cron workers from executing queued scheduled jobs

## Problem

Adopted from `mine-py#0@5cbd64d4`.

`tasks.worker-start-no-cron` currently disables `WorkerSettings.cron_jobs`, but
the worker still exposes scheduled task execution functions in
`WorkerSettings.functions`. A no-cron worker therefore does not schedule new
cron jobs, but it can still execute already queued scheduled work from Redis.

mine-py verified the launch flag behavior with an updated fast-domain submodule:

```text
FAST_DOMAIN_ARQ_CRON_ENABLED=0 -> WorkerSettings.cron_jobs == 0
FAST_DOMAIN_ARQ_CRON_ENABLED=1 -> WorkerSettings.cron_jobs == 47
```

The remaining gap is that no-cron mode still exposes random scheduled jobs:

```text
FAST_DOMAIN_ARQ_CRON_ENABLED=0 -> WorkerSettings.cron_jobs == 0, WorkerSettings.functions == 131
```

Examples seen in `WorkerSettings.functions` include:

```text
invoke_random_task:ani-dani.crawl-detail
invoke_random_task:ani-dani.crawl-list
invoke_random_task:ani-bandai.crawl-detail
invoke_random_task:ani-niconico.crawl-detail
```

This is visible with `arq_random` because the planner cron enqueues deferred
jobs for a window, and those deferred jobs can run later under a no-cron worker.
mine-py observed Redis result keys matching `get_random_deferred_job_id()` and
TaskLog rows for random-window crawl tasks at non-boundary times on
2026-06-27.

The exact-boundary TaskLog rows from mine-py may also indicate an overlapping
cron-enabled scheduler, so do not treat every observed row as proof of this
fast-domain bug. The confirmed fast-domain problem is narrower: no-cron workers
can execute already queued scheduled jobs because scheduled execution functions
remain registered.

## Proposed Solution

Define and enforce this operator semantic:

`tasks.worker-start-no-cron` means the worker must not schedule or execute
scheduled work. It must remain usable for API/on-demand/background jobs that are
not cron-origin jobs.

Keep `FAST_DOMAIN_ARQ_CRON_ENABLED=0` as the source of truth for worker launch
mode, but apply it to scheduled execution functions as well as `cron_jobs`.

Cover both scheduled forms:

- `arq_cron` invoke task wrappers registered as cron definitions.
- `arq_random` deferred execution jobs, because they are regular worker jobs but
  originate from a planner cron.

Prefer a fail-closed implementation. If a no-cron worker sees an already queued
scheduled job, it should not run the task body. Either omit the scheduled
function from `WorkerSettings.functions` so Arq rejects it as unknown, or use a
guarded wrapper that rejects/skips with a clear message. Do not silently execute
the task body.

## Impact

- `src/fast_domain/arq/worker_builder.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/invoke/README.md`
- Worker operators who rely on no-cron mode as an emergency fallback.
- Downstream projects such as mine-py that define many scheduled crawl tasks.

## Constraints

- Preserve API/on-demand execution for `api_enabled=True` tasks in no-cron mode.
- Do not require mine-py-side config hook changes.
- Do not purge Redis queues as part of worker startup. Queue cleanup is an
  operator action and should not be hidden inside no-cron launch.
- Keep current cron-enabled behavior for normal workers.
- Keep issue and code changes ASCII-safe where issuekit requires it.

## Duplication, Performance, And Security Notes

- Duplicate registration: avoid keeping scheduled-only execution wrappers in
  both cron and no-cron worker modes. The function list should reflect the
  launch mode so no-cron workers do not expose unnecessary scheduled functions.
- Duplicate code: centralize the launch-mode decision and scheduled-function
  classification so `arq_cron` and `arq_random` do not grow parallel filtering
  branches with repeated logic.
- Performance: compute the allowed function set during worker settings build in
  O(n) over registered jobs and cron definitions. Do not inspect Redis queues or
  perform per-job runtime scans just to decide whether a function is allowed.
- Performance: no-cron mode should reduce function registration size for large
  downstream projects rather than add extra wrappers for every scheduled task
  unless rejection logging is explicitly needed.
- Security: fail closed. A no-cron worker must not execute periodic maintenance,
  crawl, purge, verification, or other scheduled work just because a job was
  already queued before the operator switched modes.
- Security: keep `FAST_DOMAIN_ARQ_CRON_ENABLED` validation strict. Invalid
  values should still fail startup instead of defaulting to a permissive mode.
- Security: do not allow API/on-demand registration to make a scheduled-only task
  executable unless the task is explicitly `api_enabled=True`.

## Implementation Plan

1. Review `build_registry()`, `_build_functions()`, and invoke bridge
   registration to identify which `JobDefinition` values are scheduled-origin
   jobs.
2. Add a small metadata or classification path that marks normal API/on-demand
   jobs separately from scheduled-origin jobs.
3. Apply `_worker_launch_cron_enabled()` to function registration so no-cron mode
   excludes `arq_cron` execution wrappers and `arq_random` deferred execution
   jobs.
4. Preserve registration of API/on-demand jobs in no-cron mode.
5. Keep cron-enabled mode behavior unchanged.
6. Update Arq and invoke docs to state that no-cron means scheduled work is not
   scheduled or executed by that worker.
7. Include mine-py-oriented smoke commands in the verification notes, but do not
   require mine-py changes for this fast-domain issue.

## Acceptance Criteria

- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, `WorkerSettings.cron_jobs` is empty.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, queued `arq_cron` invoke task bodies
  cannot execute under the no-cron worker.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, queued `arq_random` deferred task
  bodies cannot execute under the no-cron worker.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, `WorkerSettings.functions` does not
  include scheduled-only function names such as `invoke_random_task:*`.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, API/on-demand jobs for
  `api_enabled=True` tasks remain registered and executable.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=1` or an unset env var, existing cron and
  random scheduled behavior remains unchanged.
- Invalid `FAST_DOMAIN_ARQ_CRON_ENABLED` values still fail startup.
- Tests cover queued-job execution or worker function availability, not only
  `cron_jobs` length.
- Docs clarify that no-cron workers do not run scheduled work, including
  already queued scheduled-origin jobs.

## Test Plan

- `uv run pytest tests/unit_tests/arq/test_worker_builder.py -v`
- `uv run pytest tests/unit_tests/arq/test_invoke_bridge.py -v`
- `uv run pytest tests/integration_tests/invoke/test_arq_cron_bridge.py -v`
- `uv run pytest tests/integration_tests/assets/test_arq_worker_cron_settings.py -v`
- Add or update focused tests that create sample `arq_cron`, `arq_random`, and
  `api_enabled=True` tasks, then assert no-cron `WorkerSettings.functions`
  excludes scheduled-origin names while retaining on-demand names.
- Run `issuekit validate` after issue or doc changes.

Downstream smoke command for mine-py after the fix:

```powershell
$env:CONFIG_HOOK='mine_py.config_hook:hook_config'
$env:FAST_DOMAIN_ARQ_CRON_ENABLED='0'
uv run python -c "from fast_domain.arq.worker import WorkerSettings; print(len(WorkerSettings.cron_jobs), [f.name for f in WorkerSettings.functions if f.name.startswith('invoke_random_task:')][:5])"
```

## Related Resources

- Origin: `mine-py#0@5cbd64d4`
- Adopted proposal:
  `docs/issues/incoming/adopted/mine_py__0__prevent_no_cron_workers_from_executing_queued_scheduled_jobs.md`
- Prior issue:
  `docs/issues/completed/181_worker_launch_mode_controls_arq_cron.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-27

## Completion Notes

- Approved no-cron scheduled execution filtering implementation.
- Verification: `uv run pytest tests/unit_tests/arq/test_worker_registry.py tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/arq/test_invoke_bridge.py -v; uv run pytest tests/integration_tests/invoke/test_arq_cron_bridge.py -v; uv run pytest tests/integration_tests/assets/test_arq_worker_cron_settings.py -v; uv run ruff check changed arq files`
