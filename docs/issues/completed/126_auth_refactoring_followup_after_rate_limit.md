# Issue: auth refactoring follow-up after login rate limit / JWT ops

## Status

- Created: 2026-05-07
- Completed: 2026-05-07
- Priority: medium
- Complexity: medium

## Summary

After the JWT ops and login rate limit work, the auth package still had several
cleanup and correctness follow-ups. This issue tracked the remaining items and
has been completed in focused phases.

## Completed Work

### Phase 1: Dead API and structure cleanup

- Removed unused `decorators.inject_current_user_dependency`.
- Removed unused `schemas.LoginRequest` and the tests that only covered that
  non-runtime schema.
- Removed the `RepomBase` `ImportError` fallback in `auth/models.py`; auth
  already requires `repom.database` elsewhere.
- Updated `docs/guides/auth/implementation_check.md` to describe the current
  `auth/api/routes/` package layout.
- Rewrote `src/fast_domain/auth/__init__.py` as a UTF-8 package docstring and
  kept the package root free of runtime imports.

### Phase 2: Login rate limit correctness

- Added expired-entry sweeping and a maximum retained counter cap to
  `InMemoryLoginRateLimitStore`.
- Changed Redis rate limit increment to a Lua script so counter creation and
  TTL assignment happen atomically.
- Changed missing client-host handling to skip IP and email+IP buckets instead
  of sharing a global `"unknown"` bucket.
- Added a production warning when login rate limiting is enabled with the
  process-local memory store.
- Updated auth guide notes for memory-store limitations and missing client IP
  behavior.

### Phase 3: Backend and token metadata performance

- Cached FastAPI Users dependency signature parameter names so `_call_dependency`
  no longer inspects the dependency signature on every request.
- Removed module-import-time `configure_auth()` from `auth/backend.py`; router
  creation and testing helpers still configure auth explicitly.
- Added `FastDomainJWTStrategy.write_token_with_metadata()` and used it in the
  login route so the normal login path can build expiration metadata without
  decoding the newly issued JWT.

### Phase 4: Admin password guard alignment

- Added `requires_admin_password_guard(...)`.
- `UserManager.create()` now rejects the built-in default admin password in
  production for both the configured `default_admin_role` and roles that satisfy
  the built-in admin hierarchy, such as `admin`.

## Verification

Executed:

```bash
poetry run pytest tests/unit_tests/test_auth_rate_limit.py tests/unit_tests/test_auth_backend.py tests/unit_tests/test_auth_jwt.py tests/unit_tests/test_auth_schemas.py tests/unit_tests/test_auth_models.py tests/unit_tests/test_auth_decorators.py -q
poetry run pytest tests/integration_tests/test_auth_integration.py tests/integration_tests/test_optional_auth.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_create_admin_command.py tests/unit_tests/tasks/test_auth_tasks.py -q
poetry run invoke auth.status
poetry run invoke auth.doctor
poetry run python -m compileall -q src/fast_domain/auth tests/unit_tests/test_auth_rate_limit.py tests/unit_tests/test_auth_backend.py tests/unit_tests/test_auth_jwt.py tests/unit_tests/test_auth_models.py tests/unit_tests/test_auth_decorators.py tests/unit_tests/test_auth_schemas.py
```

Notes:

- `poetry run ruff ...` failed before lint execution because the local pyenv
  shim returned a non-zero exit status.
- `poetry run python -m ruff ...` confirmed `ruff` is not installed in the
  active Poetry environment.

## Downstream Check

mine-py (`C:\Users\jj\Desktop\workspace_main\projects\mine-py`) was checked as
a fast-domain consumer.

Findings:

- No mine-py source or test references were found for the removed
  `LoginRequest` schema or `inject_current_user_dependency` helper.
- mine-py imports auth runtime dependencies from concrete modules such as
  `fast_domain.auth.dependencies`, which remains the supported path.
- mine-py auth tests import `create_auth_router` from
  `fast_domain.auth.api.routes`, which remains compatible.
- mine-py login rate limit config already requires Redis in production-like
  environments and only allows memory store for local manual checks, so the new
  production memory-store warning does not require a project-side config change.
- Running mine-py auth-focused tests against this fast-domain checkout via
  `PYTHONPATH` passed:

```powershell
$env:PYTHONPATH='C:\Users\jj\Desktop\workspace_main\projects\fast-domain\src;C:\Users\jj\Desktop\workspace_main\projects\fast-domain\submod\repom'
poetry run pytest tests/routes/test_auth_login_rate_limit_contract.py tests/unit_tests/test_auth_jwt_config_hook.py -q
```

Result: `13 passed`.

Conclusion: no new mine-py code-change proposal is needed for this fast-domain
follow-up. mine-py will only need the normal `submod/fast-domain` revision
refresh when it chooses to consume this fast-domain commit.
