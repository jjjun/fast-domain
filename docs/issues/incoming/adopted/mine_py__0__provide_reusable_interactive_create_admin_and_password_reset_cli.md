---
origin: mine-py#0@ee19ec76
to: fast-domain
reply_to: 
created: 2026-06-04
title: Provide reusable interactive create-admin and password-reset CLIs in fast-domain auth
---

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
