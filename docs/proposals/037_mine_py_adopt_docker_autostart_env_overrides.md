# Proposal #037: mine-py should adopt fast-domain Docker auto-start env overrides

## Metadata

| Item | Value |
|------|---|
| ID | 037 |
| Target package | `mine-py` |
| Type | migration / guide |
| Status | implemented |
| Created | 2026-05-23 |
| Updated | 2026-05-23 |

---

## Summary

fast-domain now exposes explicit runtime environment overrides for PostgreSQL
and Redis Docker auto-start policy. This proposal records the adopted fast-domain
contract and the recommended mine-py follow-up.

The accepted policy is Option A from mine-py's proposal #058: Docker auto-start
is controlled by explicit fast-domain env variables. fast-domain does not infer
external infrastructure from `DATABASE_URL`, `POSTGRES_HOST`, or `REDIS_HOST`.

---

## Background

repom runtime env override helpers let downstream projects point database and
Redis connection values at external services. For example, mine-py can set
`REPOM_DATABASE_URL`, `POSTGRES_HOST`, `REDIS_HOST`, or `REDIS_PORT` after
project defaults are applied.

Docker auto-start is a separate concern. It belongs to fast-domain's application
lifecycle policy:

- `config.db.postgres_docker_auto_start`
- `config.db.postgres_docker_start_timeout`
- `config.arq.redis_docker_auto_start`
- `config.arq.redis_docker_start_timeout`

Without an explicit fast-domain env contract, operators could point repom
connection values at external infrastructure while fast-domain still attempted
to bootstrap local Docker containers.

---

## Current State And Problem

### Current State

fast-domain has implemented explicit env overrides:

| Environment variable | Applied config value |
|---|---|
| `FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START` | `config.db.postgres_docker_auto_start` |
| `FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT` | `config.db.postgres_docker_start_timeout` |
| `FAST_DOMAIN_REDIS_DOCKER_AUTO_START` | `config.arq.redis_docker_auto_start` |
| `FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT` | `config.arq.redis_docker_start_timeout` |

Boolean values accept `1` / `true` / `yes` / `on` and `0` / `false` / `no` /
`off`. Timeout values must be integers greater than 0.

### Problem

mine-py and other downstream projects must now document and use the fast-domain
env variables when they want external PostgreSQL or Redis services. Repom env
variables still control connection values only; they do not control Docker
bootstrap.

---

## Proposed Change

### Proposal

mine-py should adopt the fast-domain Option A contract:

```env
FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false
FAST_DOMAIN_REDIS_DOCKER_AUTO_START=false
```

When external PostgreSQL is used:

```env
REPOM_DATABASE_URL=postgresql+psycopg://user:pass@db.example.internal:5432/app
FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false
```

When external Redis is used:

```env
REDIS_HOST=redis.example.internal
REDIS_PORT=6379
FAST_DOMAIN_REDIS_DOCKER_AUTO_START=false
```

mine-py should keep `POSTGRES_PORT` / `REDIS_PORT` documented as repom runtime
connection overrides, not Docker host-port overrides.

### Non-goals

- Do not implement external host / URL auto-detection in mine-py.
- Do not infer Docker auto-start from `DATABASE_URL`, `POSTGRES_HOST`, or
  `REDIS_HOST`.
- Do not move Docker lifecycle policy into repom.

---

## Impact

### Impact On mine-py

- mine-py can keep DB / Redis connection value handling in the `RepomConfig`
  branch of `src/mine_py/config_hook.py`.
- mine-py docs should mention that external services require explicit
  `FAST_DOMAIN_*_DOCKER_AUTO_START=false`.
- No mine-py domain code should need changes.

### Impact On fast-domain

fast-domain has already implemented the policy in:

- `src/fast_domain/config_hooks/docker_autostart.py`
- `src/fast_domain/config_hook.py`
- `.env.example`
- `docs/guides/config_hook.md`
- `docs/guides/postgres_docker.md`
- `docs/guides/arq/redis_docker.md`

---

## Migration Or Rollout Notes

Recommended mine-py rollout:

1. Update mine-py config hook docs to list the four fast-domain Docker
   auto-start env variables.
2. Update local / CI `.env.example` guidance for external PostgreSQL and Redis.
3. Keep repom runtime env override adoption focused on repom connection config.
4. Add a small smoke check or config test if mine-py wraps fast-domain config
   hook behavior.

---

## Related Files

fast-domain:

- `src/fast_domain/config_hooks/docker_autostart.py`
- `src/fast_domain/config_hook.py`
- `docs/issues/completed/157_docker_autostart_runtime_env_overrides.md`
- `docs/guides/config_hook.md`
- `docs/guides/postgres_docker.md`
- `docs/guides/arq/redis_docker.md`

mine-py:

- `docs/proposals/058_fast_domain_runtime_env_autostart_policy.md`
- `docs/issues/active/213_apply_repom_runtime_env_overrides.md`
- `src/mine_py/config_hook.py`

---

## Discussion Log

### 2026-05-23

- mine-py proposed aligning Docker auto-start policy with repom runtime env
  overrides.
- fast-domain reviewed the proposal and accepted Option A only.
- Option B, automatic external host / URL detection, was deferred because URL
  and host classification can disable local Docker unexpectedly.

---

## Decision

- Decision: Implemented
- Date: 2026-05-23
- Related issue: `docs/issues/completed/157_docker_autostart_runtime_env_overrides.md`
