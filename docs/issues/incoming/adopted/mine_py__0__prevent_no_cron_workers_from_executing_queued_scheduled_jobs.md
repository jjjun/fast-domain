---
origin: mine-py#0@5cbd64d4
to: fast-domain
reply_to: 
created: 2026-06-27
title: Prevent no-cron workers from executing queued scheduled jobs
---

# Proposal: Prevent no-cron workers from executing queued scheduled jobs

## Problem

mine-py still observed scheduled task execution after starting the worker with:

```powershell
uv run invoke tasks.worker-start-no-cron
```

fast-domain commit `93b5a89` correctly moved cron scheduling control into the worker launch path. In mine-py with the updated submodule, direct verification shows:

```text
FAST_DOMAIN_ARQ_CRON_ENABLED=0 -> WorkerSettings.cron_jobs == 0
FAST_DOMAIN_ARQ_CRON_ENABLED=1 -> WorkerSettings.cron_jobs == 47
```

`tasks.worker-start-no-cron --worker-module bogus.module.WorkerSettings` also prints the expected child env override:

```text
Worker env overrides: {'FAST_DOMAIN_ARQ_CRON_ENABLED': '0', 'FAST_DOMAIN_ARQ_WORKER_MODULE': 'bogus.module.WorkerSettings'}
```

However, current no-cron worker settings still include scheduled-task execution functions in `WorkerSettings.functions`:

```text
FAST_DOMAIN_ARQ_CRON_ENABLED=0 -> WorkerSettings.cron_jobs == 0, WorkerSettings.functions == 131
```

The first functions include random/deferred scheduled execution names such as:

```text
invoke_random_task:ani-dani.crawl-detail
invoke_random_task:ani-dani.crawl-list
invoke_random_task:ani-bandai.crawl-detail
invoke_random_task:ani-niconico.crawl-detail
```

This means a no-cron worker does not schedule new cron jobs, but it can still execute cron-origin jobs that were already in Redis. `arq_random` makes this especially visible: a cron planner can enqueue deferred jobs for the window, and those deferred jobs may run later under a no-cron worker.

Observed mine-py Redis evidence after the incident:

```text
arq:queue zcard == 0
arq:result:ani-bandai.crawl-detail:20260627T110000Z:0
arq:result:ani-dani.crawl-detail:20260627T110000Z:0
arq:result:ani-dani.crawl-list:20260626T000000Z:7
arq:result:ani-niconico.crawl-detail:20260627T110000Z:0
```

Those result keys match the `get_random_deferred_job_id()` shape.

TaskLog evidence from mine-py around 2026-06-27 20:00-21:00 JST includes random-window crawl tasks starting at non-boundary times:

- `ani-dani.crawl-detail` at 2026-06-27 20:38:46 JST
- `ani-niconico.crawl-detail` at 2026-06-27 20:45:00 JST
- `ani-bandai.crawl-detail` at 2026-06-27 20:59:48 JST

There were also exact-boundary cron task logs at 20:15, 20:20, 20:25, 20:30, etc. Those exact-boundary rows indicate that a cron-enabled scheduler may also have been running at those times, or overlapping long enough to enqueue regular cron jobs. The separate confirmed fast-domain gap is that no-cron workers can execute already queued scheduled jobs.

## Proposed change

Define and enforce the operator semantics of `tasks.worker-start-no-cron`.

Expected operator semantics from mine-py: a no-cron worker should not execute scheduled/cron-origin work. It should be safe as an emergency fallback worker for API/on-demand/background jobs without continuing periodic maintenance/crawl tasks.

Possible implementation directions:

1. Keep `FAST_DOMAIN_ARQ_CRON_ENABLED=0` as the launch-mode source of truth.
2. When cron launch mode is disabled, prevent scheduled execution functions from being available to the worker, not only `cron_jobs`.
3. Cover both scheduled forms:
   - normal `arq_cron` wrappers registered as cron definitions
   - `arq_random` deferred execution jobs, because they are registered as normal jobs but originate from planner cron
4. Decide how to handle already queued scheduled jobs when a no-cron worker sees them:
   - fail as unknown function by omitting those functions from `WorkerSettings.functions`, or
   - register guarded wrappers that skip/reject with a clear message, or
   - move scheduled jobs to a separate queue so no-cron workers never consume them

The important behavior is that no-cron workers must not run scheduled task bodies.

## Acceptance criteria

- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, `WorkerSettings.cron_jobs` is empty.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, normal `arq_cron` task bodies cannot execute from already queued cron jobs.
- With `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, `arq_random` deferred task bodies cannot execute from already queued deferred random jobs.
- API/on-demand jobs registered through `api_enabled=True` still work in no-cron mode.
- Tests cover queued-job execution behavior, not only `cron_jobs` length.
- Docs clarify whether no-cron means only "do not schedule new cron jobs" or "do not run scheduled work". mine-py needs the latter.

## Downstream impact

mine-py should not need project-side config-hook changes. After fast-domain fixes the worker semantics, mine-py should re-run:

```powershell
$env:CONFIG_HOOK='mine_py.config_hook:hook_config'
$env:FAST_DOMAIN_ARQ_CRON_ENABLED='0'
uv run python -c "from fast_domain.arq.worker import WorkerSettings; print(len(WorkerSettings.cron_jobs), [f.name for f in WorkerSettings.functions if f.name.startswith('invoke_random_task:')][:5])"
```

and a runtime smoke check with `uv run invoke tasks.worker-start-no-cron`.
