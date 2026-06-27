---
id: 181
status: completed
priority: medium
created: 2026-06-27
completed: 2026-06-27
stage: done
origin: mine-py#0@3a141cf1
title: Worker launch mode controls Arq cron
---

# Issue #181: Worker launch mode controls Arq cron

## Problem

`uv run invoke tasks.worker-start-no-cron` is expected to start an Arq worker
without cron jobs. In downstream projects that use their own `CONFIG_HOOK`, the
child process receives `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, but cron can still be
registered because the env value is currently translated through
`fast_domain.config_hook`.

This exposes a design problem: cron enablement is a worker launch mode, not an
application config value. Users choose the worker mode through:

- `uv run invoke tasks.worker-start` for a cron-enabled worker
- `uv run invoke tasks.worker-start-no-cron` for a worker without cron

`config.arq.cron_enabled` therefore adds an extra control plane that is hard to
explain, depends on config hook behavior, and duplicates the command-level
choice.

## Proposed Solution

Make the worker launch mode the only source of truth for cron registration.

- Keep `tasks.worker-start` as the cron-enabled worker command.
- Keep `tasks.worker-start-no-cron` as the no-cron worker command.
- Use `FAST_DOMAIN_ARQ_CRON_ENABLED` only as a child-process launch flag passed
  by invoke tasks or by operators who call `uv run arq ...` directly.
- Read `FAST_DOMAIN_ARQ_CRON_ENABLED` in the worker build path, not in
  `config_hook`.
- Remove `config.arq.cron_enabled` from `ArqConfig`.
- Remove the ARQ cron env override from `fast_domain.config_hook`.
- Do not add a reusable `fast_domain.config_hooks.arq` helper for cron mode.

Default behavior:

- Env unset: cron is enabled.
- Env true: cron is enabled.
- Env false: cron is disabled.
- Invalid env value: startup fails with a clear `ValueError`.

Backward compatibility for `config.arq.cron_enabled` is intentionally not
required for this issue.

## Impact

- `src/fast_domain/arq/config.py`
- `src/fast_domain/arq/tasks/tasks.py`
- `src/fast_domain/arq/worker_builder.py`
- `src/fast_domain/config_hook.py`
- `docs/guides/arq/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/config_hook.md`
- Tests that currently assert or mutate `config.arq.cron_enabled`

## Implementation Plan

1. Remove `cron_enabled` from `ArqConfig`.
2. Remove `FAST_DOMAIN_ARQ_CRON_ENABLED` handling from `fast_domain.config_hook`.
3. Remove any `config.arq.cron_enabled` mutations in runtime check helpers.
4. Add a small worker-build helper that parses `FAST_DOMAIN_ARQ_CRON_ENABLED`
   and returns the effective launch-mode cron flag.
5. Update `_build_cron_jobs()` to use the launch-mode helper instead of config.
6. Keep `tasks.worker-start` and `tasks.worker-start-no-cron` passing explicit
   `FAST_DOMAIN_ARQ_CRON_ENABLED` values to the child process.
7. Remove or simplify dead code around ARQ worker env overrides, including
   redundant docs and tests.
8. Update guides so cron mode is documented under Arq worker startup, not
   config hook runtime overrides.

## Test Plan

- Unit test that `_build_cron_jobs()` returns cron jobs when
  `FAST_DOMAIN_ARQ_CRON_ENABLED` is unset.
- Unit test that `_build_cron_jobs()` returns cron jobs when
  `FAST_DOMAIN_ARQ_CRON_ENABLED=1`.
- Unit test that `_build_cron_jobs()` returns an empty list when
  `FAST_DOMAIN_ARQ_CRON_ENABLED=0`.
- Unit test that invalid `FAST_DOMAIN_ARQ_CRON_ENABLED` raises `ValueError`.
- Unit test that `tasks.worker-start` passes `FAST_DOMAIN_ARQ_CRON_ENABLED=1`.
- Unit test that `tasks.worker-start-no-cron` passes
  `FAST_DOMAIN_ARQ_CRON_ENABLED=0`.
- Update or remove tests that reference `config.arq.cron_enabled`.
- Run:
  `uv run pytest tests/unit_tests/tasks/test_arq_tasks.py tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/test_arq_config_integration.py -q`
- Run:
  `issuekit generate-indexes`
- Run:
  `issuekit validate`

## Related Resources

- Incoming proposal: `mine-py#0@3a141cf1`
- `docs/issues/incoming/adopted/mine_py__0__extract_reusable_arq_env_override_config_hook.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/config_hook.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-27

## Completion Notes

- Approved by codex.
- Verification: `uv run pytest tests/unit_tests/tasks/test_arq_tasks.py tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/test_arq_config_integration.py tests/integration_tests/assets/test_arq_worker_cron_settings.py -q; uv run ruff check src/fast_domain/arq src/fast_domain/config_hooks src/fast_domain/runtime_env.py tests/unit_tests/tasks/test_arq_tasks.py tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/test_arq_config_integration.py tests/integration_tests/assets/test_arq_worker_cron_settings.py; issuekit validate; issuekit check-encoding`
