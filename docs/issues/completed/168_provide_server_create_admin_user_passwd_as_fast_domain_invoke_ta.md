---
id: 168
status: completed
priority: medium
created: 2026-06-05
completed: 2026-06-05
stage: done
origin: mine-py#0@f33bed11
title: Provide server/create-admin/user-passwd as fast-domain invoke tasks (auto-registered via feature declaration) so consumers need no wrapper scripts
---

# Issue #168: Provide server/create-admin/user-passwd as fast-domain invoke tasks (auto-registered via feature declaration) so consumers need no wrapper scripts

## Problem

Adopted from an incoming cross-project proposal.

## Proposed Solution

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

## Scope decision (overrides the proposal's compatibility note)

The maintainer decided **backward compatibility is NOT required**. So unlike the
proposal (which kept the console scripts alongside the new tasks), this issue
goes **invoke-only**: remove the `server`, `create-admin`, and `user-passwd`
entries from fast-domain `[project.scripts]` and provide them solely as invoke
tasks. This makes the collision structurally impossible (the names no longer
exist as console scripts in either repo) and removes the redundant entrypoints.

## Implementation Plan (codex-ready)

Design principle: **reuse existing entrypoints, add no parallel logic.** The
three tasks are thin wrappers over code that already exists
(`fast_domain.run.main`, `create_admin.main`, `user_passwd.main`); they only
adapt invoke params -> the existing argparse `main(argv)` / `run.main()`.

### Confirmed against the codebase (no need to re-verify)

- `FastDomainConfig.get_task_packages()` (`src/fast_domain/config.py:131-149`)
  merges consumer `tasks.task_packages` with every enabled feature
  declaration's `task_packages`.
- The **`tasks` feature** already declares the package
  `fast_domain.invoke.tasks` (`src/fast_domain/feature_registry.py:36`,
  `enabled_attr="tasks.enable"`). So **no new feature declaration is needed** --
  any task module placed under `fast_domain/invoke/tasks/` auto-merges into
  every consumer collection when `tasks.enable` is true (every invoke user).
- Task discovery is **explicit import**, not auto-walk:
  `src/fast_domain/invoke/tasks/__init__.py` does
  `import fast_domain.invoke.tasks.tasks`. The loader then scans `sys.modules`
  for submodules of the package (`loader.py:124`). => the new module MUST be
  imported from `__init__.py` or it will not be discovered.
- `@task` (`fast_domain.invoke.task`) supports bare and parametrized use, a
  `name=` kebab override, `help={...}`, and standard invoke params; the task
  function takes the invoke context `c` as its first arg
  (`src/fast_domain/invoke/decorators.py`).
- The auth CLIs' `main(argv)` already do model loading + `auth_users` preflight
  + prompts + `run_cli` exit mapping (#167). Delegating to them means zero
  duplicated auth/prompt logic here.
- The reloader caveat is real: `run.main` calls
  `uvicorn.run("fast_domain:app", reload=is_dev)` (`src/fast_domain/run.py:30`);
  in reload mode the child process re-imports the app and does NOT inherit the
  invoke loader's in-process `sys.path` insert.

### 1. New task module `src/fast_domain/invoke/tasks/ops.py`

```python
"""Operator workflow tasks: server, create-admin, user-passwd."""
from __future__ import annotations

from fast_domain.invoke import task


@task(name="server")
def server(c):
    """Launch the fast-domain app (uvicorn)."""
    import os
    from fast_domain.config import config
    from fast_domain.run import main

    # The uvicorn reloader spawns a child process that re-imports the app and
    # does NOT inherit the invoke loader's in-process sys.path insert. Put
    # config.root_path on PYTHONPATH so src.* discovery works in the child.
    # Idempotent and harmless when reload is off.
    root = str(config.root_path)
    current = os.environ.get("PYTHONPATH", "")
    parts = current.split(os.pathsep) if current else []
    if root not in parts:
        os.environ["PYTHONPATH"] = os.pathsep.join([root, *parts])

    main()


@task(
    name="create-admin",
    help={
        "email": "Admin email (prompted if omitted)",
        "password": "Admin password (prompted via getpass if omitted)",
        "display-name": "Optional display name",
    },
)
def create_admin(c, email=None, password=None, display_name=None):
    """Create an admin user interactively."""
    from invoke import Exit

    from fast_domain.auth.scripts.create_admin import main as cli_main

    argv: list[str] = []
    if email:
        argv += ["--email", email]
    if password:
        argv += ["--password", password]
    if display_name:
        argv += ["--display-name", display_name]

    code = cli_main(argv)
    if code != 0:
        raise Exit(code=code)


@task(
    name="user-passwd",
    help={"email": "Target user email"},
)
def user_passwd(c, email):
    """Reset a user's password interactively."""
    from invoke import Exit

    from fast_domain.auth.scripts.user_passwd import main as cli_main

    code = cli_main(["--email", email])
    if code != 0:
        raise Exit(code=code)
```

Notes:
- `email`/`password` omitted on `create-admin` -> `cli_main` prompts (argparse
  optional + getpass), so the interactive flow is preserved.
- `user_passwd`'s `email` has no default -> invoke makes `--email` required and
  errors cleanly before delegating (the underlying CLI also requires it).
- Tasks raise `invoke.Exit(code)` so `uv run invoke ...` returns the CLI's exit
  code.

### 2. Register the module (explicit import)

In `src/fast_domain/invoke/tasks/__init__.py` add:

```python
import fast_domain.invoke.tasks.ops  # noqa: F401
```

No change to `feature_registry.py` -- the `tasks` feature already ships the
`fast_domain.invoke.tasks` package.

### 3. Remove the console scripts (invoke-only)

In `pyproject.toml` `[project.scripts]`, delete:

```toml
server = "fast_domain.run:main"
create-admin = "fast_domain.auth.scripts.create_admin:main"
user-passwd = "fast_domain.auth.scripts.user_passwd:main"
```

Keep `e2e`, `fast-domain-info`, `asset-runtime-check`. Do NOT delete the
underlying modules: `create_admin.main` / `user_passwd.main` are now called by
the tasks, `create_admin_user_sync()` is still used by
`fast_domain.auth.tasks.auth` and `create_admin.py`'s `__main__`, and
`fast_domain.run.main` is called by the `server` task.

### 4. Update active docs / tooling that reference `uv run server`

(History under `docs/issues/**` is immutable -- do NOT touch it.)

- `.vscode/tasks.json:9`  `uv run server` -> `uv run invoke server`
- `README.md:30,43,50`    `uv run server` -> `uv run invoke server`
- `docs/guides/production.md:8`  update the `uv run server` sentence to
  `uv run invoke server` (still backed by `fast_domain.run:main`)
- `docs/guides/config_hook.md:312`  `... uv run server` -> `... uv run invoke server`
- `docs/guides/architecture_vision.md:72,172`  `uv run server` -> `uv run invoke server`
- `docs/guides/invoke/README.md`  document the three new ops tasks
  (`server` / `create-admin` / `user-passwd`).

## Test Plan

Invoke `Task` objects expose the raw callable as `.body`; call that directly in
unit tests (pass a dummy context, e.g. `None`, since the bodies do not use `c`).

- Discovery (new file, e.g. `tests/unit_tests/invoke/test_ops_tasks.py`):
  - With `tasks.enable=True`, `config.get_task_packages()` includes
    `fast_domain.invoke.tasks`, and
    `fast_domain.invoke.loader.list_tasks_from_config()` (or
    `load_task_collection_from_config()`) exposes task names `server`,
    `create-admin`, `user-passwd`.
- `create-admin` task: monkeypatch
  `fast_domain.auth.scripts.create_admin.main` to record argv and return 0;
  call `ops.create_admin.body(None, email="a@b.com", password="pw",
  display_name="A")`; assert argv == `["--email","a@b.com","--password","pw",
  "--display-name","A"]`. Then make it return 1 and assert `invoke.Exit` is
  raised with `code == 1`. Also assert omitted args produce a shorter argv
  (prompt path).
- `user-passwd` task: monkeypatch `...user_passwd.main`; assert argv ==
  `["--email","u@b.com"]`; assert `Exit` on non-zero return.
- `server` task: monkeypatch `fast_domain.run.main` to a no-op recorder and set
  a known `config.root_path`; call `ops.server.body(None)`; assert
  `config.root_path` is on `os.environ["PYTHONPATH"]` and that a second call is
  idempotent (no duplicate entry). Restore env via monkeypatch.
- Regression / lint:
  - `uv run pytest`
  - `uv run ruff check .` (import-order rule `I`)
  - Manual smoke: `uv run invoke --list` shows the three tasks;
    `uv run invoke create-admin --help` and `uv run invoke user-passwd --help`
    render; existing `uv run invoke <other>` tasks still load.
- Runtime E2E: not applicable (no assets / YouTube / ffprobe surface touched).

## Related Resources

- Origin proposal: `mine-py#0@f33bed11` (supersedes the withdrawn
  `config.root_path` injection proposal)
- Predecessor: completed issue #167 (the auth CLIs these tasks wrap)
- Downstream: mine-py issue #240 (delete its server/auth wrappers once this
  ships and the submodule pin is bumped)
- On completion, reflect back with `issuekit propose --reply 168` so mine-py can
  unblock #240.

## Handoff

- Summary: Added root-level invoke tasks for server, create-admin, and user-passwd; removed colliding console scripts; updated docs/tooling and unit coverage.
- Branch: `main`
- Commit: `084adc5`

**Completed**: 2026-06-05

## Completion Notes

- Approved by codex.
- Verification: `Reviewed commit 084adc5 on main. Matches the invoke-only plan and improves on it. New src/fast_domain/invoke/tasks/ops.py defines server/create-admin/user-passwd as thin wrappers: server prepends config.root_path to PYTHONPATH (idempotent) for the uvicorn reload child then calls run.main; create-admin/user-passwd build argv and delegate to the existing #167 auth CLI main(), raising invoke.Exit(code) on non-zero. To get TOP-LEVEL task names (uv run invoke server, not ops.server), codex re-exported the three tasks from invoke/tasks/__init__.py and added a generic __fast_domain_skip_task_collection__ guard in loader.py so the ops submodule is not collected twice -- a sound deviation from the plan's plain import. Console scripts server/create-admin/user-passwd removed from pyproject [project.scripts] (invoke-only; underlying modules kept since create_admin_user_sync, the auth tasks, and run.main still use them). Docs/tooling updated (.vscode/tasks.json, README, production.md, config_hook.md, architecture_vision.md, invoke/README.md) from `uv run server` to `uv run invoke server`; docs/issues history untouched. Verification: uv run pytest tests/unit_tests/invoke/test_ops_tasks.py -> 7 passed (root discovery incl. negative ops.* assertions, argv delegation + prompt path, Exit on failure, required-email, PYTHONPATH idempotency); full invoke suite tests/unit_tests/invoke -> 117 passed (loader skip-flag did not break existing collection); uv run invoke --list shows top-level server/create-admin/user-passwd (existing auth.create-admin is a separate namespace, no collision); ruff check on the four changed source/test files -> All checks passed (the 21 repo-wide ruff errors are pre-existing in alembic/versions, submod/repom, tasks.py, and the pre-existing test_registry.py, none in this diff). Approved.`
