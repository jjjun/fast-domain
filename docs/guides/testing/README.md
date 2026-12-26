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
- `synchronous_errorlog_capture`

For tests that share one in-memory SQLite connection across threads, use the
`synchronous_errorlog_capture` fixture from `fast_domain.testing.fixtures` to
persist captured warnings in the emitting thread. The
`fast_domain.testing.synchronous_errorlog_capture(**config_overrides)` context
manager provides the same behavior with configuration overrides and stops
capture on exit. It always sets `persist_synchronously = True` and defaults
`dedup_window_seconds` to `0` (pass the override to keep deduplication).
Capture is a process-wide singleton, so if an app created with
`config.errorlog.enable` already installed asynchronous capture, the helper
raises `RuntimeError` instead of silently keeping the asynchronous settings:
enter the helper before building the app, or set
`config.errorlog.persist_synchronously = True` in the test configuration.
Synchronous persistence makes the logging call wait for the database write;
ordinary production capture remains asynchronous by default, and production
startup rejects `persist_synchronously` (see the
[Error Log Guide](../errorlog.md)).

## Database Fixtures In A Downstream Project

`repom.testing` creates the rollback-backed `db_test` and `async_db_test`
fixtures. Pass a `model_loader` that imports every model a test uses before the
fixture engine creates tables. Model tables are not created automatically at
application runtime.

```python
# tests/conftest.py
import pytest
import pytest_asyncio
from repom.testing import create_async_test_fixtures, create_test_fixtures


def load_test_models():
    import your_project.models  # Import every model used by tests.


db_engine, db_test = create_test_fixtures(
    model_loader=load_test_models,
    bind_global_manager=True,
)
async_db_engine, async_db_test = create_async_test_fixtures(
    model_loader=load_test_models,
    bind_global_manager=True,
)


@pytest.fixture(scope="function", autouse=True)
def bind_sync_test_engine(db_engine):
    from repom.database import Base, get_db_manager

    load_test_models()
    with get_db_manager().bind_engine_for_tests(db_engine):
        Base.metadata.create_all(bind=db_engine)
        yield


@pytest_asyncio.fixture(scope="function", autouse=True)
async def bind_async_test_engine(request):
    if "async_db_test" not in request.fixturenames:
        yield
        return

    from repom.database import Base, get_db_manager

    engine = request.getfixturevalue("async_db_engine")
    load_test_models()
    with get_db_manager().bind_engine_for_tests(engine):
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield
```

The autouse fixtures bind repom's global manager to the test engine while tests
run. The repeated `create_all()` calls ensure the tables for loaded models are
present if a test disposed the manager's engine. `create_test_fixtures()` and
`create_async_test_fixtures()` roll back writes made through `db_test` and
`async_db_test` when each test ends.

### Session-less decorator endpoints

A decorated endpoint without a `session` parameter (the internal session mode
described in the [Decorators guide](../decorators/README.md)) takes its session
from repom's global manager. `bind_global_manager=True` makes `db_test` and
`async_db_test` bind that manager to the connection of the running test, so the
manager's sessions join the fixture transaction through savepoints. This
repository's `tests/conftest.py` builds both fixtures with the flag, like the
recipe above.

- A test that requests `db_test` rolls back the writes of sync (`def`)
  session-less endpoints when it ends. A test that requests `async_db_test`
  rolls back the writes of async (`async def`) session-less endpoints.
- In such a test, the endpoint reads rows written through the fixture session,
  and the fixture session reads rows written by the endpoint.
- Each fixture covers one kind of endpoint. `test_client_factory` and
  `api_client` request only `db_test`; `auth_client_factory` and
  `auth_api_client` request both fixtures. Add `async_db_test` to the arguments
  of a test that calls an async session-less write endpoint through
  `test_client_factory` or `api_client`.
- A test that does not request the matching fixture gets no rollback for that
  kind of endpoint. The endpoint then uses the database the manager is bound
  to at that moment. For a sync endpoint that is the test database, because
  the autouse fixture binds it in every test: the write is committed there,
  and later tests in the same run read the row. For an async endpoint it is
  the test database only after an earlier test of the run has requested
  `async_db_test`; the write is then committed there in the same way. Before
  that, the manager creates its own engine from `repom.config.config.db_url`;
  with the in-memory SQLite URL of the test environment that database has no
  tables, and the request fails with
  `sqlite3.OperationalError: no such table`. Such a test can pass in a full
  run and fail when it is run alone. Request the matching fixture in every
  test that calls a session-less endpoint.
- Fixtures built without `bind_global_manager=True` leave the manager's
  sessions outside the fixture transaction, so the fixture rollback does not
  cover session-less endpoints. With the autouse fixtures of the recipe and
  the in-memory SQLite database, a session-less write in a test that requests
  the fixture then fails with
  `sqlite3.OperationalError: cannot start a transaction within a transaction`.

With these fixtures, an endpoint does not need a `session` parameter to be
isolated in tests.

### Authentication fixtures and helpers

Authentication routes use `async_db_test`. Create users that must log in with
`await create_db_test_users(async_db_test, ...)`; users inserted into `db_test`
are in a separate database and cannot authenticate through those routes.
`auth_client_factory(app)` binds the auth routes to `async_db_test` and, by
default, sync business routes to `db_test`.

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
the default `fast_domain.app`, and enables user registration for its test app
so its documented registration and user-creation examples work. Use
`auth_client_factory` with your own app to test other routers.

Helper functions:

- `create_test_user_with_role(..., tenant=..., base_path=...)` — optional
  `tenant` (default: the client's configured `config.auth.tenant`). A
  non-default tenant logs in through the `config.auth.tenant_mounts` entry
  named by `tenant` (or `base_path` when given explicitly); when no mount
  serves the tenant, it falls back to the direct-insert path and skips login,
  returning `access_token=None`. When the target mount disables public
  registration, the helper inserts the user directly and still logs in through
  that mount. Passing `sync_db_session` also selects direct insertion; that
  session must point to the database used by the auth mount. See the
  [Tenants guide](../auth/tenants.md#testing-two-mounts) for a two-mount recipe.
  Emails are stored lowercased through `normalize_email()`, the same as the
  real write paths, so a mixed-case `email` is written and returned in its
  normalized form. `create_db_test_users()` and `create_db_test_users_sync()`
  normalize the address built from `email_prefix`/`email_domain` the same way.
- `authenticated_request(...)`
- `rsa_test_key_pair()` returns in-memory RS256 private/public PEM strings and
  a key id.
- `mock_external_idp(monkeypatch)` mocks an external OAuth IdP for
  `config.ai.external_auth` tests: it serves a generated JWKS to the shared
  JWKS cache without network access and returns a handle with `issuer`,
  `jwks_url` and `mint(...)`. See
  [External IdP auth](../ai/README.md#testing-external-auth).
- `iter_routes_with_dependencies(app)` yields each HTTP route, its methods, and
  dependency callables flattened through the route's FastAPI dependency tree.
- `tenant_mount_for_path(path)` returns the resolved auth mount for a path, or
  `None` when no mount serves it.

`create_test_user_with_role(...)` returns a dictionary with `user`,
`access_token`, `token_type`, and `csrf_token`. Login is skipped, and
`access_token`, `token_type`, and `csrf_token` are `None`, in two cases: no
mount serves the tenant (see above), or the mount has password login disabled
(`allow_password_login=False`) and therefore has no login route.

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

Tests must not use the real network. An autouse fixture blocks DNS lookups and
socket connections to non-loopback hosts. Mark a module or test with
`allow_network` only for opt-in suites that need a real external service.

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

Before reporting a change as done, run the lockfile check, lint, and the test
suite, as the CI `Test` job does:

```bash
uv lock --check
uv run ruff check src tests tasks.py benchmarks --no-cache
uv run pytest
```

CI runs this job on both `ubuntu-latest` and `windows-latest`. A test that
asserts POSIX-only behavior (file modes, signals) must carry
`pytest.mark.skipif(os.name == "nt", reason=...)`; a Windows-only test uses
`skipif(os.name != "nt", ...)`.

## Opt-In Suites

A plain `uv run pytest` skips the tests in this section, because each of them
needs something that the default environment does not provide. Add `-rs` to
list the skipped tests with their reasons.

| Tests | Run only when | CI |
|---|---|---|
| [PostgreSQL-gated tests](#postgresql-gated-tests) | `FAST_DOMAIN_TEST_POSTGRES_URL` is set | `PostgreSQL integration` job |
| [Real Redis test](#real-redis-test) | `USE_REAL_REDIS=true` | not run |
| [Playwright Chromium tests](#playwright-chromium-tests) | Playwright's Chromium is installed | not run |

Benchmark-marked tests are also left out of the default run; see
[Common Commands](#common-commands).

### PostgreSQL-gated tests

These test files require `FAST_DOMAIN_TEST_POSTGRES_URL`:

- `tests/integration_tests/invoke/test_remote_resources_postgres.py`
- `tests/integration_tests/invoke/test_remote_resource_paths.py`
- `tests/integration_tests/test_work_claims_postgres.py`
- `tests/integration_tests/assets/test_asset_verification_postgres.py`
- `tests/unit_tests/test_alembic_namespace.py`

CI runs them in the `PostgreSQL integration` job. To run them locally against
the `fast_domain_postgres` container, use database `fast_domain_test`, port
`25434`, and role `repom`. Load `POSTGRES_PASSWORD` from this checkout's `.env`
into your shell (URL-encode it if it contains reserved characters such as `@`,
`:` or `/`), then run:

```bash
export FAST_DOMAIN_TEST_POSTGRES_URL="postgresql+psycopg://repom:${POSTGRES_PASSWORD}@localhost:25434/fast_domain_test"
uv run pytest \
  tests/integration_tests/invoke/test_remote_resources_postgres.py \
  tests/integration_tests/invoke/test_remote_resource_paths.py \
  tests/integration_tests/test_work_claims_postgres.py \
  tests/integration_tests/assets/test_asset_verification_postgres.py \
  tests/unit_tests/test_alembic_namespace.py -rs
```

### Real Redis test

`tests/integration_tests/test_arq_integration.py` opens the Arq Redis pool
against a real Redis server and pings it. The test is skipped unless
`USE_REAL_REDIS=true`. No CI job sets that variable.

The test connects to the host, port, and database given by `REDIS_HOST`,
`REDIS_PORT`, and `REDIS_DB`, which default to `localhost`, `6379`, and `0`.
The password is `repom.config.config.redis.password`.
[Redis Docker](../arq/redis_docker.md) describes the local Redis container,
which publishes host port `26381`, and how `REDIS_PASSWORD` sets the password.
To run the test against that container:

```bash
USE_REAL_REDIS=true REDIS_PORT=26381 \
  uv run pytest tests/integration_tests/test_arq_integration.py -rs
```

### Playwright Chromium tests

`tests/integration_tests/assets/test_screenshot_capture_browser_guards.py`
launches a real Chromium through Playwright and checks the egress guards of
screenshot capture against HTTP servers that the tests start on `127.0.0.1`.
The whole file is skipped with the reason `Playwright Chromium is not
installed` unless the Chromium executable of the installed `playwright`
package exists.

`uv sync --all-extras --dev` installs the `playwright` package but not the
browser, and no CI job installs the browser, so CI always skips this file.
Install Chromium once, then run the file when you change screenshot capture or
its egress guards:

```bash
uv run playwright install chromium
uv run pytest tests/integration_tests/assets/test_screenshot_capture_browser_guards.py -rs
```

## Common Commands

Fast local runs (no coverage, no `htmlcov`):

```bash
uv run pytest
uv run pytest tests/unit_tests/
uv run pytest tests/integration_tests/
uv run pytest tests/unit_tests/assets tests/integration_tests/assets
```

Run benchmark-marked cases explicitly:

```bash
uv run pytest -m run_benchmark
```

Parallel runs use pytest-xdist workers:

```bash
uv run pytest -n 4
```

Each worker imports the full application, so memory use grows with the worker
count. Choose a worker count that fits the machine's available memory.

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
