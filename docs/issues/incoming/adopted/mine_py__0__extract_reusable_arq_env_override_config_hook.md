---
origin: mine-py#0@3a141cf1
to: fast-domain
reply_to: 
created: 2026-06-27
title: Extract reusable Arq env override config hook
---

# Proposal: Extract reusable Arq env override config hook

## Problem

mine-py found that `uv run invoke tasks.worker-start-no-cron` still starts a worker with cron jobs registered when the project uses `CONFIG_HOOK=mine_py.config_hook:hook_config`.

The fast-domain task itself passes the expected child-process env override:

- `tasks.worker-start` passes `FAST_DOMAIN_ARQ_CRON_ENABLED=1`
- `tasks.worker-start-no-cron` passes `FAST_DOMAIN_ARQ_CRON_ENABLED=0`

`fast_domain.arq.worker_builder._build_cron_jobs()` also correctly returns an empty list when `config.arq.cron_enabled` is false.

The gap is that fast-domain's standard `config_hook.py` handles `FAST_DOMAIN_ARQ_WORKER_MODULE` and `FAST_DOMAIN_ARQ_CRON_ENABLED` inline, but there is no reusable helper under `fast_domain.config_hooks`. Downstream projects with their own config hook must duplicate this logic or silently miss the env override.

## Evidence from mine-py

With `CONFIG_HOOK=mine_py.config_hook:hook_config` and `FAST_DOMAIN_ARQ_CRON_ENABLED=0`:

- `fast_domain.config.config.arq.cron_enabled` remains `True`
- `fast_domain.arq.worker.WorkerSettings.cron_jobs` contains 47 cron jobs

With `CONFIG_HOOK=fast_domain.config_hook:hook_config` and the same env:

- `fast_domain.config.config.arq.cron_enabled` becomes `False`

## Proposed change

Add a reusable helper, for example:

`src/fast_domain/config_hooks/arq.py`

```python
def apply_arq_env_overrides(config: dataclass) -> None:
    if getattr(config, package_name, None) != fast_domain:
        return

    raw_worker_module = os.getenv(FAST_DOMAIN_ARQ_WORKER_MODULE)
    if raw_worker_module:
        config.arq.worker_module = raw_worker_module

    raw_cron_enabled = os.getenv(FAST_DOMAIN_ARQ_CRON_ENABLED)
    if raw_cron_enabled is not None:
        config.arq.cron_enabled = _parse_bool_env(
            FAST_DOMAIN_ARQ_CRON_ENABLED,
            raw_cron_enabled,
        )
```

Prefer reusing or moving the existing boolean parsing from `config_hooks/docker_autostart.py` so invalid boolean values fail consistently.

Then update fast-domain's own `src/fast_domain/config_hook.py` to call `apply_arq_env_overrides(config)` instead of carrying the inline env reads.

## Acceptance criteria

- `FAST_DOMAIN_ARQ_WORKER_MODULE` and `FAST_DOMAIN_ARQ_CRON_ENABLED` are applied through a reusable `fast_domain.config_hooks` helper.
- fast-domain's default `hook_config()` uses that helper.
- Downstream projects can import the helper and call it from their own `FastDomainConfig` block.
- Tests cover at least:
  - `FAST_DOMAIN_ARQ_CRON_ENABLED=0` sets `config.arq.cron_enabled` to false.
  - `FAST_DOMAIN_ARQ_CRON_ENABLED=1` sets it to true.
  - `FAST_DOMAIN_ARQ_WORKER_MODULE` overrides `config.arq.worker_module`.
  - Invalid boolean values for `FAST_DOMAIN_ARQ_CRON_ENABLED` raise a clear error, if consistent with other config hook helpers.

## Downstream impact

mine-py will wait for this helper before changing its local config hook, then call the new helper from `src/mine_py/config_hook.py` so `tasks.worker-start` and `tasks.worker-start-no-cron` share the same fast-domain-defined env semantics.
