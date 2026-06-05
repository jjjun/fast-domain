---
origin: mine-py#0@f33bed11
to: fast-domain
reply_to: 
created: 2026-06-05
title: Provide server/create-admin/user-passwd as fast-domain invoke tasks (auto-registered via feature declaration) so consumers need no wrapper scripts
---

# Proposal: Provide server/create-admin/user-passwd as fast-domain invoke tasks (auto-registered via feature declaration) so consumers need no wrapper scripts

## Origin / supersedes

From mine-py. This SUPERSEDES the earlier proposal "Inject config.root_path
into sys.path in fast-domain entrypoints" (mine-py#0), which has been withdrawn
from your incoming. Reason: the invoke layer already provides the needed
project-root bootstrap for free, so this is a lighter and cleaner solution.

## Problem

A consumer with a repo-root `src/` layout (routers/models/tasks referenced as
`src.domains.*`) cannot use fast-domain's `server` / `create-admin` /
`user-passwd` console scripts directly, because nothing puts the project root
on `sys.path`:

- `fast_domain.run.main` uses `config.root_path` only for uvicorn reload dirs.
- `basekit.discovery` calls `importlib.import_module("src.domains...")` with no
  `sys.path` setup.
- The auth CLIs' `load_models_quietly` imports model locations with no path
  setup.

So consumers wrap each console script with a `sys.path.insert(0, root)` shim,
and must re-declare `server` / `create-admin` / `user-passwd` in their own
`[project.scripts]`, which then collide with fast-domain's same-named console
scripts (nondeterministic install-order winner).

## Key insight (already works for tasks)

The invoke task path already solves the bootstrap:

1. `invoke/loader.py` (load): when invoke locates `tasks.py`, it inserts the
   enclosing directory (the project root) at `sys.path[0]` before importing /
   running tasks. This is exactly what the consumer shim does, for free.
2. A consumer's root `tasks.py` already delegates to
   `fast_domain.invoke.loader.load_tasks_from_config()` (fast-domain owns the
   invoke layer).
3. `FastDomainConfig.get_task_packages()` merges consumer `task_packages` with
   every enabled feature declaration's `task_packages` /
   `task_packages_attr`. So tasks shipped by fast-domain and registered via a
   feature declaration appear in EVERY consumer's collection with zero consumer
   config.

Evidence: mine-py's existing `src.domains.*.tasks` invoke tasks already run via
this path (project root on `sys.path` thanks to the invoke loader).

## Proposal

1. Define invoke `@task`s in fast-domain for the three operator workflows,
   reusing existing code:
   - `server` -> launch the app (wrap `fast_domain.run.main`).
   - `create-admin` -> interactive admin creation (wrap
     `fast_domain.auth.scripts.create_admin:main`).
   - `user-passwd` -> interactive password reset (wrap
     `fast_domain.auth.scripts.user_passwd:main`).
2. Register that task module via a feature declaration's `task_packages` (a
   core/ops feature that is enabled by default) so it auto-merges into
   `get_task_packages()` for all consumers without consumer config.
3. Keep the existing console scripts for standalone fast-domain users; no
   removal required. Consumers using a `src.*` layout should prefer
   `uv run invoke <task>`.

## Caveat to handle: server + uvicorn reload

`fast_domain.run.main` runs `uvicorn.run("fast_domain:app", reload=is_dev)`.
In reload mode uvicorn spawns a fresh child process that re-imports the app;
that child does NOT inherit the invoke loader's in-process `sys.path` insert,
so `src.*` discovery can fail in the reloader child. The `server` task should
ensure the child can import the project root, e.g. prepend `config.root_path`
to `PYTHONPATH` in the environment before `uvicorn.run` when reload is enabled
(or run without reload). `create-admin` / `user-passwd` are single-process and
unaffected. Please handle or document.

## Outcome for consumers (mine-py)

- Delete the wrapper modules `server.py`, `create_admin.py`, `user_passwd.py`,
  `_auth_cli.py`, `_runtime_path.py`.
- Remove the `server` / `create-admin` / `user-passwd` entries from
  `[project.scripts]` (collision gone; these become invoke tasks).
- Run `uv run invoke server | create-admin | user-passwd`.
- Net: zero consumer wrapper code for these operations.

## Note on the migration hint (cosmetic)

The only consumer-specific behavior mine-py injects (besides root_path) is a
custom `ensure_auth_users_table(migration_hint=...)` message. Losing it is
acceptable. Optionally support a config-driven hint; not required.

## Impact (fast-domain)

- New invoke task module (e.g. `fast_domain/invoke/tasks/ops.py` or similar)
- Feature declaration registration (`task_packages`)
- `docs/guides/invoke/README.md`
- Tests: tasks are discoverable via `get_task_packages()` and runnable

## Reference (mine-py evidence)

- `.venv/Lib/site-packages/invoke/loader.py` (lines ~84-87: sys.path insert)
- mine-py root `tasks.py` delegates to `load_tasks_from_config()`
- `src/mine_py/config_hooks/domains.py` (all paths are `src.domains.*`)
- `submod/fast-domain/src/fast_domain/config.py` `get_task_packages()` merges
  feature-declaration task packages
- mine-py wrappers to be removed: `src/mine_py/scripts/{server,create_admin,user_passwd,_auth_cli,_runtime_path}.py`
