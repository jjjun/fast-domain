---
id: 193
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Add parameters to arq random invoke tasks
---

# Issue #193: Add parameters to arq random invoke tasks

## Problem

Random scheduled invoke tasks use a two-step execution path:

1. a planner cron calculates random offsets and enqueues deferred jobs
2. the deferred job executes the invoke task

The deferred execution currently runs with an empty kwargs payload. Unlike
normal cron, parameters must be carried through the planner enqueue boundary,
which makes this more complex than `arq_cron.parameters`.

## Proposed Solution

Allow `arq_random` metadata to include a `parameters` object:

```python
@task(
    track=True,
    arq_random={
        "runs": 5,
        "window": "1d",
        "parameters": {"mode": "full"},
    },
)
def sync_feed(c, mode="incremental"):
    ...
```

Validate the configured parameters at worker registration time using the shared
helper from issue #191. The planner should enqueue each deferred random job with
the normalized parameters, and the deferred random job runner should pass them
to `execute_task_object()`.

## Impact

- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `src/fast_domain/invoke/metadata.py`
- `src/fast_domain/invoke/registry.py`
- `tests/unit_tests/arq/test_invoke_bridge.py`
- worker builder tests for scheduled-origin functions if needed
- invoke guide and API docs

## Implementation Plan

1. Extend `_normalize_arq_random()` to allow a `parameters` key whose value must
   be a JSON object.
2. Keep existing `runs` and `window` validation unchanged.
3. Validate `arq_random.parameters` against the target invoke task during random
   task registration.
4. Pass normalized parameters into `create_invoke_random_planner_task()`.
5. Include those parameters in each deferred `redis.enqueue_job()` call.
6. Update `create_invoke_random_task()` so the deferred runner accepts
   `kwargs` or `parameters` from arq and passes them to `execute_task_object()`.
7. Preserve stable random job ids so rerunning the planner remains idempotent.
8. Document visibility and secret-handling expectations for scheduled
   parameter values.

## Test Plan

- Add decorator tests for accepted and rejected `arq_random.parameters` values.
- Add unit tests proving the random planner enqueues deferred jobs with the
  configured parameters.
- Add unit tests proving the random deferred runner passes received parameters
  into `execute_task_object()`.
- Add a regression test that planner reruns keep the same stable job ids.
- Run:
  - `uv run pytest tests/unit_tests/invoke/test_task_decorator.py tests/unit_tests/arq/test_invoke_bridge.py tests/unit_tests/arq/test_worker_builder.py -q`
  - `uv run ruff check src/fast_domain/invoke src/fast_domain/arq tests/unit_tests/invoke tests/unit_tests/arq`
  - `uv run issuekit check-encoding`
  - `issuekit validate`

## Related Resources

- Depends on issues #191 and #192.
- `src/fast_domain/arq/invoke_bridge.py`
- `src/fast_domain/invoke/decorators.py`
- `docs/guides/invoke/README.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved arq random invoke task parameters.
- Verification: `Ran invoke decorator/arq bridge/worker builder unit tests, invoke cron/routes integration tests, ruff check for invoke/arq sources and tests, issuekit check-encoding, and issuekit validate during approval.`
