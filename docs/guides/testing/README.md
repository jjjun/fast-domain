# Fast Domain Testing Guide

This guide is the entry point for fast-domain testing.

## Read Order

1. this page
2. [Basic Testing](./basic_testing.md)
3. [Async Testing](./async_testing.md)
4. [Assets Testing](./assets_testing.md) when changing assets

## Decide Test Type First

Use Unit Test for:

- serializers
- validators
- pure services
- duplicate-check logic

Use Integration Test for:

- endpoint request and response contracts
- auth enforcement
- DB persistence behavior
- file upload and media delivery

## Main Fixtures

- `db_test`
- `async_db_test`
- `test_client_factory`
- `api_client`
- `auth_client_factory`
- `auth_api_client`

`auth_client_factory(app, auth_config=None, sync_db_session=None,
transaction_dependency=None, tenant_mounts=None)` accepts these extra arguments:

- `sync_db_session`: sync session overriding `get_db_session` (defaults to the
  `db_test` fixture)
- `transaction_dependency`: a dependency such as `repom.database.get_db_transaction`
  to override with `sync_db_session`, for write endpoints that depend on it
- `tenant_mounts`: `TenantMount` list applied to `config.auth.tenant_mounts`

On teardown the factory clears the dependency overrides it installed and
restores `config.auth` to the value it had when the fixture started.

`auth_api_client` builds a bare `FastAPI()` app with only the auth router, not
the default `fast_domain.app`; use `auth_client_factory` with your own app to
test other routers.

Helper functions:

- `create_test_user_with_role(..., tenant=..., base_path=...)` — optional
  `tenant` (default: the client's configured `config.auth.tenant`). A
  non-default tenant logs in through the `config.auth.tenant_mounts` entry
  named by `tenant` (or `base_path` when given explicitly); when no mount
  serves the tenant, it falls back to the direct-insert path and skips login,
  returning `access_token=None`. See the
  [Tenants guide](../auth/tenants.md#testing-two-mounts) for a two-mount recipe.
  Emails are stored lowercased through `normalize_email()`, the same as the
  real write paths, so a mixed-case `email` is written and returned in its
  normalized form. `create_db_test_users()` and `create_db_test_users_sync()`
  normalize the address built from `email_prefix`/`email_domain` the same way.
- `authenticated_request(...)`

`create_test_user_with_role(...)` returns a dictionary with `user`,
`access_token`, `token_type`, and `csrf_token`. When no mount serves the tenant
(see above), login is skipped and `access_token`, `token_type`, and
`csrf_token` are `None`.

`fast_domain.testing` also exports `get_auth_headers(token)`, which builds the
`Authorization: Bearer ...` headers that `authenticated_request(...)` uses, and
`default_google_profile(**overrides)`, which returns a `GoogleSignupProfile` for
the default tenant's `{base_path}/google/id-token` path (for
`config.auth.google_signup_profiles`).

## Auth Testing Patterns

### Admin-only endpoint

Expected cases:

- unauthenticated: `401`
- authenticated regular user: `403`
- authenticated admin: `200` / `201`

Use `authenticated_request(...)` for Bearer-based access checks.

### Cookie-based media endpoint

For browser-style media delivery tests:

1. create and log in a user with `create_test_user_with_role(...)`
2. call the media URL with plain `client.get(...)`
3. clear cookies when you need an anonymous request

Current canonical example:

- `GET /media/assets/{id}`

Suggested cases:

- `public` asset is accessible without login
- `authenticated` asset returns `401` without login and `200` with logged-in user
- `admin` asset returns `403` for regular user and `200` for admin

## Files And Assets

Current split:

- general file upload
  - `POST /files/upload`
- asset media delivery
  - `GET /media/assets/{id}`

Do not write new tests against the removed endpoint:

- `GET /files/{path}`

## Setup And Verification

Contributor setup for running the tests (the same install CI uses, without
`--locked`):

```bash
uv sync --all-extras --dev
```

Do not use a bare `uv sync` or `uv sync --extra <name>` in a checkout. uv syncs
exactly, so it uninstalls every extra that was not requested (auth, assets,
sqlite, ...), and the autouse fixture in `tests/conftest.py` then fails every
test on import. Per-extra install commands belong to downstream projects; see
[Installation Extras](../installation.md).

Before reporting a change as done, run lint and the test suite, as CI does:

```bash
uv run ruff check src tests --no-cache
uv run pytest
```

## Common Commands

Fast local runs (no coverage, no `htmlcov`):

```bash
uv run pytest
uv run pytest tests/unit_tests/
uv run pytest tests/integration_tests/
uv run pytest tests/unit_tests/assets tests/integration_tests/assets
```

The default `-q --tb=short` configuration keeps successful runs compact while
retaining a final summary and short tracebacks for failures. Add `-v` or `-vv`
when troubleshooting requires individual test names. Use `-s` to show captured
stdout and stderr, or `--log-cli-level=INFO` to show live logs.

For agent-driven failure triage, keep the first pass small and rerun only the
failing test with more detail:

```bash
uv run pytest --tb=line --maxfail=1
uv run pytest path/to/test.py::test_name -vv --tb=short
```

Coverage is opt in. Run it explicitly when you need a coverage report:

```bash
uv run pytest --cov=src/fast_domain --cov-report=term-missing --cov-report=html
```

When an agent only needs the total coverage percentage, suppress the detailed
per-file report and print the recorded total separately:

```bash
uv run pytest --cov=src/fast_domain --cov-report=
uv run coverage report --format=total
```

Coverage is no longer part of the default `addopts`, so `--no-cov` is no
longer needed for focused runs. It only stays useful when you add `--cov`
yourself but want to skip coverage for one command.

For broad assets changes, also follow the runtime E2E checklist in
[Assets Testing](./assets_testing.md#large-assets-change-verification).

## Related Guides

- [Assets Guide](../assets/README.md)
- [Auth Guide](../auth/README.md)
- [Files Guide](../files/README.md)
- [Installation Extras](../installation.md)
- `submod/repom/docs/guides/testing/README.md`（`submod/repom` が存在する場合）
