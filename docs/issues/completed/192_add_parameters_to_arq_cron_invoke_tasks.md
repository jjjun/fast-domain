---
id: 192
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Add parameters to arq cron invoke tasks
---

# Issue #192: Add parameters to arq cron invoke tasks

## Problem

Invoke tasks can be scheduled with `arq_cron`, but scheduled execution currently
always calls the task with an empty kwargs payload:

```python
execute_task_object(..., kwargs={})
```

That prevents cron schedules from supplying task parameters such as retention
limits, modes, or filters. The decorator also rejects any `arq_cron` key outside
`name`, `hour`, `minute`, `timeout`, and `max_tries`, so there is no public place
to declare scheduled parameters.

## Proposed Solution

Allow `arq_cron` metadata to include a `parameters` object:

```python
@task(
    track=True,
    arq_cron={
        "hour": 3,
        "minute": 15,
        "parameters": {"retention_days": 30},
    },
)
def cleanup(c, retention_days=7):
    ...
```

At worker registration time, validate and normalize this object using the shared
parameter helper from issue #191. At cron execution time, pass the normalized
parameters into `execute_task_object()`.

## Impact

- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `src/fast_domain/invoke/metadata.py`
- `src/fast_domain/invoke/registry.py`
- `tests/unit_tests/arq/test_invoke_bridge.py`
- `tests/integration_tests/invoke/test_arq_cron_bridge.py`
- invoke guide and API docs

## Implementation Plan

1. Extend `_normalize_arq_cron()` to allow a `parameters` key whose value must
   be a JSON object.
2. Preserve schedule fields used by arq (`name`, `hour`, `minute`, `timeout`,
   `max_tries`) as they work today.
3. Validate `arq_cron.parameters` against the target invoke task during cron
   registration.
4. Pass the normalized parameters to `create_invoke_cron_task()` and then to
   `execute_task_object(..., kwargs=...)`.
5. Decide and document the public metadata behavior for `GET /tasks`.
   If `arq_cron` is exposed unchanged, document that scheduled parameter values
   are visible through task metadata and should not contain secrets.
6. Keep `arq_random` parameters out of scope for this issue.

## Test Plan

- Add decorator tests for accepted and rejected `arq_cron.parameters` values.
- Add unit tests proving cron task registration passes configured parameters to
  the runner.
- Add integration tests proving a cron scheduled invoke task receives the
  configured kwargs and still creates/finalizes TaskLog rows.
- Add a regression test for invalid configured parameter names.
- Run:
  - `uv run pytest tests/unit_tests/invoke/test_task_decorator.py tests/unit_tests/arq/test_invoke_bridge.py -q`
  - `uv run pytest tests/integration_tests/invoke/test_arq_cron_bridge.py -q`
  - `uv run ruff check src/fast_domain/invoke src/fast_domain/arq tests/unit_tests/invoke tests/unit_tests/arq tests/integration_tests/invoke`
  - `uv run issuekit check-encoding`
  - `issuekit validate`

## Related Resources

- Depends on issue #191.
- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `docs/guides/invoke/README.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved arq cron invoke task parameters.
- Verification: `Ran invoke decorator/arq bridge/service/metadata/registry unit tests, invoke cron/routes integration tests, ruff check for invoke/arq sources and tests, issuekit check-encoding, and issuekit validate during approval.`
