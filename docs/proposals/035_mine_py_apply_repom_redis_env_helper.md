# Proposal #035: mine-py should call repom Redis env helper

## Metadata

| Item | Value |
|------|---|
| ID | 035 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-20 |
| Updated | 2026-05-20 |

---

## Summary

repom now owns Redis environment override handling through
`repom.config_hooks.redis.apply_redis_env_overrides()`.

fast-domain adopted that helper so its local Redis default is applied first and
`REDIS_PORT` wins afterward. mine-py has the same project-side Redis default
pattern in `src/mine_py/config_hook.py`, so it should adopt the same helper after
refreshing its fast-domain / repom submodules.

---

## Background

repom moved Redis port environment override handling out of ad hoc properties and
into `repom.config_hooks.redis.apply_redis_env_overrides(config)`. The helper
reads `REDIS_PORT` and assigns it to `config.redis.port`.

fast-domain now calls this helper from its built-in `hook_config()` after setting
the project-specific repom Redis default (`6381`). This preserves the default
while still allowing explicit environment overrides.

mine-py uses its own `CONFIG_HOOK=mine_py.config_hook:hook_config` and sets its
own Redis default (`7379`). Because mine-py is a downstream project with its own
config hook, it should make the same ownership and ordering explicit there.

---

## Current state and problem

### Current state

- `mine-py/.env` points to `CONFIG_HOOK=mine_py.config_hook:hook_config`.
- `src/mine_py/config_hook.py` defines `DEFAULT_REDIS_PORT = 7379`.
- For `RepomConfig`, mine-py sets:
  - `config.redis.container.container_name = "mine_py_redis"`
  - `config.redis.container.host_port = DEFAULT_REDIS_PORT`
  - `config.redis.port = DEFAULT_REDIS_PORT`
- Current mine-py submodule state does not yet contain
  `repom.config_hooks.redis`.

### Problem

With the current mine-py hook, setting `REDIS_PORT` does not override the
project default:

```powershell
uv run python -c "import os; os.environ['CONFIG_HOOK']='mine_py.config_hook:hook_config'; os.environ['REDIS_PORT']='7399'; from repom.config import config; print(config.redis.port)"
```

Observed result before adopting the helper:

```text
7379
```

That means mine-py would diverge from the new repom / fast-domain config policy:
project-specific defaults are set in `hook_config()`, and environment overrides
are applied afterward by focused helper functions.

---

## Proposed change

### Proposal

1. Refresh mine-py's fast-domain / repom submodules so
   `repom.config_hooks.redis.apply_redis_env_overrides()` is available.
2. Update `src/mine_py/config_hook.py`:

```python
from repom.config_hooks.redis import apply_redis_env_overrides


DEFAULT_REDIS_PORT = 7379


def hook_config(config: dataclass) -> dataclass:
    ...
    if type(config).__name__ == "RepomConfig":
        ...
        config.redis.container.container_name = "mine_py_redis"
        config.redis.container.host_port = DEFAULT_REDIS_PORT
        config.redis.port = DEFAULT_REDIS_PORT
        apply_redis_env_overrides(config)
```

3. Add unit coverage that verifies:
   - without `REDIS_PORT`, `config.redis.port == 7379`
   - with `REDIS_PORT=7399`, `config.redis.port == 7399`
4. Update `docs/guides/development/config_hook_structure_guide.md` to list the
   repom Redis helper alongside the fast-domain helpers already used directly.

### Non-goals

- Do not introduce a mine-py-specific `MINE_REDIS_PORT` environment variable.
- Do not duplicate the Redis env parsing or validation logic in mine-py.
- Do not change PostgreSQL, pgAdmin, or ARQ Docker auto-start behavior.

---

## Impact

### Impact on mine-py

- `REDIS_PORT` becomes an intentional runtime override for
  `config.redis.port`.
- Existing local behavior is preserved when `REDIS_PORT` is not set.
- `config.redis.container.host_port` remains the mine-py default unless mine-py
  chooses to also align it with `config.redis.port`.

### Impact on fast-domain

- No additional fast-domain code change is required after proposal #002 from
  repom has been adopted.
- This proposal documents the downstream follow-up needed by mine-py's project
  hook.

---

## Migration or rollout notes

Recommended order:

1. Update mine-py's `submod/fast-domain/submod/repom` to a revision containing
   `repom.config_hooks.redis.apply_redis_env_overrides()`.
2. Update mine-py's `submod/fast-domain` to a revision containing the matching
   fast-domain hook/doc change.
3. Add the mine-py config hook call and tests.
4. Run focused verification:

```powershell
uv run ruff check src\mine_py\config_hook.py tests\unit_tests
uv run pytest tests\unit_tests\test_config_hook_adoption.py -q
```

If mine-py has Redis integration checks available in the current environment,
also run the relevant ARQ / Redis startup test or manual command.

---

## Related files

- fast-domain: `src/fast_domain/config_hook.py`
- fast-domain: `docs/guides/config_hook.md`
- repom: `repom/config_hooks/redis.py`
- repom: `repom/config.py`
- mine-py: `src/mine_py/config_hook.py`
- mine-py: `docs/guides/development/config_hook_structure_guide.md`
- mine-py: `tests/unit_tests/test_config_hook_adoption.py`

---

## Discussion log

### 2026-05-20

- repom added `repom.config_hooks.redis.apply_redis_env_overrides()`.
- fast-domain adopted the helper after setting its local Redis default.
- mine-py was checked and currently keeps `config.redis.port == 7379` even when
  `REDIS_PORT=7399` is set.

---

## Decision

Pending mine-py adoption.
