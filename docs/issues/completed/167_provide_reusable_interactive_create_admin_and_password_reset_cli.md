---
id: 167
status: completed
priority: medium
created: 2026-06-04
completed: 2026-06-05
stage: done
origin: mine-py#0@ee19ec76
title: Provide reusable interactive create-admin and password-reset CLIs in fast-domain auth
---

# Issue #167: Provide reusable interactive create-admin and password-reset CLIs in fast-domain auth

## Problem

Adopted from an incoming cross-project proposal.

## Proposed Solution

# Proposal: Provide reusable interactive create-admin and password-reset CLIs in fast-domain auth

## Origin

Proposed from mine-py. Goal: stop reimplementing auth operator CLIs in
consuming projects, and reduce consumer-side code by owning these in
fast-domain auth.

## Problem

fast-domain owns the auth domain (User model, password helper, admin
creation), but it does not expose operator-facing interactive CLIs for two
common workflows. As a result, consuming projects reimplement them and reach
into fast-domain auth internals.

Current fast-domain state:

- `fast_domain.auth.scripts.create_admin.create_admin_user(...)` exists and is
  reusable, but the only CLI entrypoint is `create_admin_user_sync()`, which
  reads `default_admin_*` from config. There is no interactive / argparse CLI
  (no `--email`, no getpass prompt, no `auth_users` table preflight).
- There is no password-reset helper at all. A repo-wide search for
  `reset_user_password` / `set_password` / `update_password` in fast_domain
  returns nothing.

What mine-py currently does as a workaround (the duplication we want to remove):

- `create_admin.py`: argparse CLI (`--email/--display-name/--password`) +
  getpass prompt + model loading + `auth_users` table preflight, then calls
  `fast_domain.auth.scripts.create_admin.create_admin_user(...)`. Only the CLI
  shell is duplicated; the core already lives in fast-domain.
- `user_passwd.py`: this is the concerning one. fast-domain has no helper, so
  mine-py assembles the auth logic itself by importing
  `fast_domain.auth.manager.get_password_helper` and
  `fast_domain.auth.models.User`, looking up by email, setting
  `hashed_password`, and committing. This is auth-domain logic living outside
  the auth domain; if fast-domain changes its hashing scheme or User model,
  this consumer code breaks silently.

Note on history: mine-py issue #234 originally decided the password-reset CLI
was a "mine-py operator workflow, not a shared fast-domain feature request."
We are deliberately revisiting that decision to reduce consumer code and keep
auth logic inside the auth domain.

## Proposed Solution

Own these in `fast_domain.auth`:

1. Add a `reset_user_password()` helper in fast-domain auth, mirroring the
   shape of `create_admin_user(...)`:
   - Signature roughly `reset_user_password(email: str, password: str,
     session=None) -> None`.
   - Look up the existing `User` by email; raise `ValueError` if not found.
   - Hash via the configured password helper and update `hashed_password`,
     commit when it owns the session (same session-handling pattern as
     `create_admin_user`).
   - Not restricted to admin accounts.
   - Do NOT add an extra weak-password guard (keep parity with mine-py #234
     intent); rely on existing hashing/runtime config.

2. Add interactive argparse CLI entrypoints under
   `fast_domain.auth.scripts`:
   - An interactive `create-admin` CLI: `--email` (prompt if omitted),
     `--password` (getpass prompt + confirmation if omitted),
     `--display-name`. Reuse `create_admin_user(...)`.
   - A `user-passwd` CLI: `--email` required, getpass prompt + confirmation,
     calls the new `reset_user_password(...)`.
   - Never print the password or hash.
   - Return clear non-zero exit codes for: empty email, confirmation
     mismatch, missing `auth_users` table, unknown user.

3. Factor the shared preflight bits into reusable helpers so consumers do not
   re-copy them:
   - model loading (`repom.utility.load_models`) with a caller-supplied
     `context` string,
   - `auth_users` table existence check that returns a clear "run migrations"
     message. The migration-command hint should be generic / overridable so it
     does not hardcode a mine-py-specific command.

4. Expose console scripts in fast-domain `pyproject.toml`:
   - `create-admin = "fast_domain.auth.scripts.create_admin:main"` (or a
     dedicated CLI module),
   - `user-passwd = "fast_domain.auth.scripts.user_passwd:main"`.
   (`server` is already exposed via `fast_domain.run:main`.)

## Non-goals / Notes

- No weak-password rejection in `reset_user_password` (per above).
- Keep `create_admin_user_sync()` (config-driven default admin) as-is; this
  proposal adds the interactive path alongside it.

## Open question (lower priority, separate from the two CLIs)

mine-py also wraps fast-domain's `server` entrypoint only to inject the project
root onto `sys.path` so `src.*` runtime discovery resolves
(`ensure_project_root_on_path`). If fast-domain's run/discovery could handle
project-root injection itself, consumers could drop that wrapper too. This is
noted for awareness; it is not required for the two CLIs above and can be a
separate proposal if you prefer.

## Impact (fast-domain)

- `src/fast_domain/auth/` (new `reset_user_password` helper)
- `src/fast_domain/auth/scripts/` (interactive create-admin + user-passwd CLIs,
  shared preflight helpers)
- `pyproject.toml` `[project.scripts]`
- Tests under `tests/` for the new helper and CLI behavior

## Reference files (in mine-py, for the duplication being removed)

- `src/mine_py/scripts/create_admin.py`
- `src/mine_py/scripts/user_passwd.py`
- `src/mine_py/scripts/server.py`
- mine-py issue: `docs/issues/completed/234_add_user_password_reset_cli.md`

## fast-domain files to build on

- `src/fast_domain/auth/scripts/create_admin.py`
- `src/fast_domain/auth/manager.py`
- `src/fast_domain/auth/models.py`
- `src/fast_domain/run.py`
- `tests/integration_tests/test_create_admin_command.py`

## Implementation Plan (codex-ready)

Design principle: **collapse duplication into one place and add as little new
code as possible.** Today `_load_models`, the getpass confirm flow, the
`auth_users` preflight, and the `main` try/except are copy-pasted across the two
mine-py scripts and fast-domain `create_admin_user_sync`. Move all of it into a
single new shared module and call it from both CLIs.

### Confirmed assumptions (no need to re-verify before coding)

- `create_admin_user_sync()` is called from `src/fast_domain/auth/tasks/auth.py:32`
  and from the `__main__` block of `create_admin.py` -> **keep its signature and
  behavior unchanged**. Add the new interactive `main()` as a separate entry and
  leave the `__main__` block calling `create_admin_user_sync()` (preserves the
  existing `python -m ...create_admin` behavior).
- `repom.database.get_sync_engine()` exists as a module-level function
  (`submod/repom/repom/database.py:594`). Use
  `sqlalchemy.inspect(get_sync_engine()).has_table("auth_users")` for the table
  check (one query instead of mine-py's full `get_table_names()` listing;
  `has_table` is already used in alembic migrations).
- `create_admin_user(...)` already uses the session-passing pattern (when
  `session is None` it opens its own session and commits) with the
  `_create_user_in_session` split (`create_admin.py:41-63`). Mirror that shape
  for `reset_user_password`.
- Keep heavy imports (repom / sqlalchemy / models) as **function-local lazy
  imports**, matching existing code (avoids circular imports, cuts CLI startup
  cost).

### 1. Add a shared preflight/prompt module

New private module `src/fast_domain/auth/scripts/_cli.py`:

```python
from __future__ import annotations
import getpass
from typing import Callable

def load_models_quietly(context: str) -> None:
    """Best-effort repom.utility.load_models (failures only warn)."""
    try:
        from repom.utility import load_models
        load_models(context=context)
        print(f"Models loaded ({context})")
    except ImportError:
        pass
    except Exception as exc:  # pragma: no cover - environment dependent
        print(f"Warning: Failed to load models: {exc}")

def ensure_auth_users_table(
    migration_hint: str = "Run your database migrations to create it.",
) -> None:
    """Raise RuntimeError if auth_users is missing. Hint is overridable."""
    from sqlalchemy import inspect
    from repom.database import get_sync_engine
    if not inspect(get_sync_engine()).has_table("auth_users"):
        raise RuntimeError(f"auth_users table does not exist. {migration_hint}")

def prompt_email(value: str | None) -> str:
    email = (value or "").strip() or input("Email: ").strip()
    if not email:
        raise ValueError("email must not be empty")
    return email

def prompt_password(value: str | None = None, *, label: str = "password") -> str:
    if value:
        return value
    pw = getpass.getpass(f"New {label}: ")
    if pw != getpass.getpass(f"Confirm {label}: "):
        raise ValueError("password confirmation does not match")
    return pw

def run_cli(action: Callable[[], None]) -> int:
    """CLI wrapper: map ValueError/RuntimeError to an Error print + exit 1."""
    try:
        action()
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        return 1
    return 0
```

This lets us delete mine-py's `_load_models`, `_prompt_password`,
`_prompt_email`, `_ensure_auth_users_table`, and the `main` try/except entirely.

### 2. Add the `reset_user_password` helper

New `src/fast_domain/auth/scripts/user_passwd.py`, using the same session
pattern as `create_admin_user`:

```python
def reset_user_password(email: str, password: str, session=None) -> None:
    from repom.database import _db_manager
    from fast_domain.auth.manager import get_password_helper
    hashed = get_password_helper().hash(password)
    if session is None:
        with _db_manager.get_sync_session() as session:
            _set_password_in_session(session, email, hashed)
            session.commit()
        return
    _set_password_in_session(session, email, hashed)

def _set_password_in_session(session, email: str, hashed_password: str) -> None:
    from sqlalchemy import select
    from fast_domain.auth.models import User
    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()
    if user is None:
        raise ValueError(f"User with email '{email}' does not exist.")
    user.hashed_password = hashed_password
    session.flush()
    print("User password updated successfully!")
    print(f"  Email: {email}")
```

Notes:
- Not restricted to admin accounts. Do **not** add an `auth.enable` check, a
  production password guard, or a weak-password rejection (per the proposal;
  those are admin-creation concerns).
- Never print the password or hash (only the email is shown above).

### 3. Add the two interactive CLIs (using the shared module)

Add to `create_admin.py` (do not touch the existing functions):

```python
def build_parser():
    import argparse
    p = argparse.ArgumentParser(description="Create an admin user interactively")
    p.add_argument("--email")
    p.add_argument("--display-name")
    p.add_argument("--password",
                   help="Prefer the interactive prompt to avoid shell history.")
    return p

def main(argv: list[str] | None = None) -> int:
    from fast_domain.auth.scripts import _cli
    args = build_parser().parse_args(argv)
    def action():
        _cli.load_models_quietly("create_admin_cli")
        _cli.ensure_auth_users_table()
        email = _cli.prompt_email(args.email)
        password = _cli.prompt_password(args.password, label="admin password")
        create_admin_user(email=email, password=password,
                          role="admin", display_name=args.display_name)
    return _cli.run_cli(action)
```

The `user_passwd.py` CLI:

```python
def build_parser():
    import argparse
    p = argparse.ArgumentParser(description="Reset a user's password interactively")
    p.add_argument("--email", required=True)
    return p

def main(argv: list[str] | None = None) -> int:
    from fast_domain.auth.scripts import _cli
    args = build_parser().parse_args(argv)
    def action():
        _cli.load_models_quietly("user_passwd_cli")
        _cli.ensure_auth_users_table()
        email = _cli.prompt_email(args.email)
        password = _cli.prompt_password(label="password")
        reset_user_password(email=email, password=password)
    return _cli.run_cli(action)

if __name__ == "__main__":
    raise SystemExit(main())
```

The non-zero exit requirements (empty email / confirmation mismatch / missing
`auth_users` / unknown user) are all raised as `ValueError`/`RuntimeError` and
turned into exit 1 by `run_cli`.

### 4. Add two lines to `[project.scripts]` in `pyproject.toml`

```toml
create-admin = "fast_domain.auth.scripts.create_admin:main"
user-passwd  = "fast_domain.auth.scripts.user_passwd:main"
```

(`server` already exists. Do not add a console script for
`create_admin_user_sync`.)

### Notes / non-goals

- `create_admin_user_sync()` and the `__main__` block of `create_admin.py` stay
  as they are.
- The migration hint defaults to a generic message. Do not hardcode a
  mine-py-specific command; consumers can override via
  `ensure_auth_users_table(migration_hint=...)`.
- "Move the `server` sys.path injection into fast-domain" is out of scope for
  this issue (the proposer says it can be a separate proposal). File a separate
  issue / `issuekit propose --reply` if wanted.

## Test Plan

New tests follow the Transaction Rollback pattern in
`tests/integration_tests/test_create_admin_command.py` (`db_test` /
`test_config` fixtures, passing `session=`).

- `reset_user_password` (new file `test_user_passwd_command.py`):
  - Existing user's hash is updated; the old password fails verification and the
    new password makes `get_password_helper().verify_and_update(...)` return
    `valid=True`.
  - Stored hash differs from the plaintext and from the previous hash.
  - Unknown email raises `ValueError` ("does not exist").
  - A non-admin role user can also be reset (confirms it is not admin-only).
- CLI (call `main(argv)` directly and assert the return code; monkeypatch
  getpass/input):
  - `create_admin` happy path: `--email/--password/--display-name` -> exit 0 and
    the User is created.
  - `user-passwd` happy path: `--email` + patched prompt -> exit 0, hash updated.
  - Confirmation mismatch -> exit 1 (monkeypatch `prompt_password` to mismatch).
  - Empty email -> exit 1.
  - The password/hash never appears in stdout (assert via capsys).
  - Missing `auth_users` -> exit 1, verified by monkeypatching
    `ensure_auth_users_table` to raise RuntimeError (do not break the real DB).
- Commands:
  - `uv run pytest tests/integration_tests/test_create_admin_command.py tests/integration_tests/test_user_passwd_command.py`
  - `uv run pytest` (full regression; existing create-admin tests must still pass)
  - `uv run ruff check .` (import-order rule `I`)
- Runtime E2E: not applicable; this change does not touch assets / YouTube /
  ffprobe etc. (does not meet the CLAUDE.md Runtime E2E trigger).

## Related Resources

- Origin proposal: `mine-py#0@ee19ec76`
- On completion, to reflect back to the origin use `issuekit propose --reply 167`
  (do not mutate the origin repo's state directly).

## Handoff

- Summary: Added shared auth CLI helpers, interactive create-admin/user-passwd console scripts, password reset helper, and integration coverage.
- Branch: `main`
- Commit: `8b39802`

**Completed**: 2026-06-05

## Completion Notes

- Approved by codex.
- Verification: `Reviewed commit 8b39802 on main. Implementation matches the plan: new shared _cli.py (load_models_quietly, ensure_auth_users_table via inspect().has_table, prompt_email, prompt_password confirm, run_cli), reset_user_password helper mirroring create_admin_user session pattern (no enable/weak-password guard, no secret printed), interactive main()/build_parser added to create_admin.py with create_admin_user_sync and __main__ untouched, and two console scripts in pyproject.toml. Verification: `uv run pytest tests/integration_tests/test_user_passwd_command.py tests/integration_tests/test_create_admin_command.py` -> 19 passed; auth regression `pytest -k "auth or admin or passwd"` -> 232 passed, 5 skipped, 0 failed (sync admin-create task path intact); `uv run ruff check` -> All checks passed. Tests cover hash update, unknown email, non-admin reset, both CLI happy paths, confirmation mismatch, empty email, missing auth_users table, and assert no password/hash leaks to stdout. Approved.`
