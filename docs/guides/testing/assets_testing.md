# Assets Testing Guide

This page documents how to test `fast_domain.assets` after the recent refactor that separated service contracts from API contracts.

## Testing Goals

Use assets tests to protect three layers separately:

1. unit tests for internal contracts
2. integration tests for DB behavior
3. integration tests for HTTP endpoint contracts

Do not use a single API test to cover strategy logic, service logic, serialization, and persistence all at once.

## Current Test Split

### Unit Tests

Use `tests/unit_tests/assets/` for:

- identity building and normalization
- strategy validation rules
- metadata parsing logic with mocks
- serializer output
- service-layer behavior with mocked repositories and sessions
- tag service behavior
- the adapter around `fast_domain.ytdlp` (`test_ytdlp_runtime.py`)

`yt-dlp` command construction, failure classification, video-id parsing and the
tool probes are tested under `tests/unit_tests/ytdlp/`, not here. Those tests
build `YtdlpSettings` and `ProxySpec` directly instead of monkeypatching
`config.assets`; see the [yt-dlp Execution Layer](../ytdlp/README.md#testing).

Unit tests should prefer:

- `Mock`
- `AsyncMock`
- in-memory model instances built directly in Python

Unit tests should avoid:

- `db_test`
- `async_db_test`
- direct assertions on database persistence

### Integration Tests

Use `tests/integration_tests/assets/` for:

- endpoint request and response contracts
- model relationship persistence and cascade behavior
- purge behavior against real rows and files
- file upload flows

Integration tests should verify the public boundary or real persistence semantics, not internal helper methods.

## Assets-Specific Rules

### Prefer Serializer Tests Over `AssetItemModel.to_dict()`

The current response contract is owned by serializer helpers in `src/fast_domain/assets/serializers.py`.

When testing response shape:

- add or update serializer unit tests
- keep API tests focused on endpoint-visible fields

Do not add new tests that depend on `AssetItemModel.to_dict()` as the primary contract.

### Prefer Service Unit Tests Over Deep API Assertions

Examples:

- identity recomputation on update belongs in `AssetItemService` unit tests
- duplicate identity handling belongs in service or identity unit tests
- tag add/remove branching belongs in `AssetTagService` unit tests

API tests should still confirm that those failures map to the correct HTTP responses.

### Patch Async Metadata Paths

For `youtube` and `link` create flows, patch the async metadata path used by
the strategy. The asset integration fixtures `youtube_metadata_stub` and
`link_metadata_stub` provide deterministic metadata for those paths;
`link_metadata_stub` is autouse under `tests/integration_tests/assets/`.

Preferred examples:

```python
monkeypatch.setattr(
    YoutubeStrategy,
    "fetch_metadata_async",
    AsyncMock(return_value=mock_metadata),
)
```

```python
monkeypatch.setattr(
    LinkStrategy,
    "fetch_metadata_async",
    AsyncMock(return_value=mock_metadata),
)
```

If a unit test directly exercises the sync metadata helper, patch the sync method there. Do not assume the async create flow calls the sync helper.

## Fixture Guidance For Assets

Use these fixtures depending on the test layer:

- `assets_api_client`
  For HTTP integration tests under `/assets`
- `configure_upload_dirs`
  For file-backed asset integration tests
- `db_test`
  For sync DB behavior such as purge service or model relationship checks
- `async_db_test`
  For async repository checks where real DB persistence matters

For unit tests, prefer local model builders such as `tests/fixtures/assets.py`.

## What To Test In Each Layer

### Good Unit Test Targets

- `AssetIdentityService.normalize_url()`
- `AssetIdentityService.ensure_unique_identity()`
- `AssetItemService.update_asset()`
- `AssetTagService.add_tags()` and `remove_tag()`
- `serialize_asset_item()` and `serialize_asset_tag()`
- strategy validation and fallback logic

### Good Integration Test Targets

- create endpoint accepts valid payload and persists expected records
- invalid payload returns the expected HTTP status and detail
- soft delete hides records from normal read
- purge removes old soft-deleted records and owned files
- link relation rows are deleted by cascade when the asset row is deleted
- failed maintenance task candidate selection respects retry metadata such as retry window, max retries, disabled flags, and force mode

### Failed Maintenance Retry Tests

Use integration tests for failed retry policy because the behavior depends on SQL filtering against persisted timestamps and counters.

Cover each failed maintenance family separately:

- asset verification: `verification_attempted_at`, `verification_retry_count`, `verification_disabled_at`
- link site checks: `site_check_attempted_at`, `site_check_retry_count`, `site_check_disabled_at`
- link screenshots: `screenshot_attempted_at`, `screenshot_retry_count`, `screenshot_disabled_at`
- YouTube thumbnails: `thumbnail_attempted_at`, `thumbnail_retry_count`, `thumbnail_disabled_at`
- YouTube downloads: `download_attempted_at`, `download_retry_count`, `download_disabled_at`

Tests should assert that old failed records are selected, recent/maxed/disabled records are skipped, and `force=True` includes otherwise skipped failed records. Also assert that reaching `max_retries` does not set a disabled timestamp.

### Testing `passive_deletes=True` Cascades

`asset_item_verification_logs`, `asset_item_job_logs`, and
`asset_item_tag_links` (`AssetItemModel.verification_logs`, `job_logs`, and
`tag_links`) use `cascade="all, delete-orphan"` with `passive_deletes=True`: the
ORM never loads or deletes the child rows itself, it trusts the DB's `ON DELETE
CASCADE`. This differs from relations like `AssetItemModel.link`, which
cascade without `passive_deletes` and so work under `db_test` with no extra
setup.

`db_test` runs against SQLite, and a stock SQLite connection does not enforce
foreign keys (including `ON DELETE CASCADE`) unless `PRAGMA foreign_keys=ON`
is set on that connection. Do not set that pragma on `db_test` itself: the
fixture's shared `:memory:` connection lives for the whole test session
(`StaticPool`), the pragma is connection-level, not transaction-level, so it
survives `db_test`'s rollback-based isolation and leaks into every later test
that shares the connection — including unrelated tests, breaking them with
`FOREIGN KEY constraint failed` on inserts that used to succeed.

Test a `passive_deletes=True` cascade with a throwaway engine instead, scoped
to the one test:

```python
import sqlalchemy as sa
from sqlalchemy.orm import Session
from repom.database import Base

engine = sa.create_engine("sqlite:///:memory:")

@sa.event.listens_for(engine, "connect")
def _enable_foreign_keys(dbapi_connection, _record):
    dbapi_connection.execute("PRAGMA foreign_keys=ON")

try:
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        ...  # create rows, delete the parent, assert the child is gone
finally:
    engine.dispose()
```

See `tests/integration_tests/assets/test_asset_item_job_log.py` for a full
example.

### Avoid These Anti-Patterns

- repeating the same validation rule in unit, service, and API tests without different coverage value
- using API tests to prove internal helper functions ran
- keeping DB-backed tests under `tests/unit_tests/assets/`
- mixing serializer contract assertions into unrelated persistence tests

## Suggested Checklist For New Assets Work

1. Add or update unit tests for the changed internal contract.
2. Add or update integration tests only for changed endpoint or persistence behavior.
3. If metadata fetching is involved, patch the async path in tests.
4. If response shape changed, update serializer tests first.
5. Run:

```bash
uv run pytest tests/unit_tests/assets tests/integration_tests/assets
```

## Large Assets Change Verification

When a change has broad impact on assets, run the regular assets pytest suite
and the relevant runtime E2E checks before considering the work complete.

Treat a change as broad impact when it touches any of these areas:

- asset models, migrations, identity rules, or detail tables
- `/assets/*` create/read/update/delete endpoints
- `/media/assets/*` delivery or visibility policy
- file-backed upload storage, purge, restore, or cleanup hooks
- audio/video metadata verification, `ffprobe`, or `assets.verify`
- YouTube thumbnail/download tasks or downloaded media delivery
- config/runtime readiness for assets, ffmpeg, ffprobe, yt-dlp, ARQ, or task API execution

Baseline command:

```bash
uv run pytest tests/unit_tests/assets tests/integration_tests/assets
```

Runtime API E2E checks:

```bash
uv run e2e video --cases all
```

When YouTube asset download behavior is affected, also run:

```bash
uv run e2e youtube
```

To run both runtime checks in sequence:

```bash
uv run e2e all
```

For a local Docker-backed runtime, prepare PostgreSQL, Redis, Alembic, and
runtime readiness first:

```bash
./scripts/setup_local_runtime.sh
```

The `e2e` command starts the API server itself, sets
`FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0` for the E2E process, ensures the
configured admin user can log in, runs the selected runtime check, and stops the
server it started. It fails closed: if something already answers at `--base-url`
it exits non-zero before sending any credentials, so a stray listener on the
port cannot collect the admin login. Reusing a running server needs an explicit
`--no-server`, and creating the admin user on such a server needs `--create-admin`
as well (see
[Assets Usage](../assets/usage.md#a-server-already-answering-at-the-base-url)).
The E2E purge calls pass explicit `asset_ids`,
which immediately purge selected soft-deleted assets regardless of retention;
the environment setting applies only to selector-based purges. These runtime
checks still require a working DB,
writable upload storage, the task API (`assets.purge`, and `assets.verify` for
the video check), and the relevant external tools. The youtube check also needs
Redis and an ARQ worker: it enqueues real ARQ jobs through
`POST /assets/youtubes/{id}/download-request`, and YouTube downloads no longer
use the task API. `e2e` starts that worker itself, but only around the youtube
case and only when it also started the server; with `--no-server`, start the
worker before the check (see
[Assets Usage](../assets/usage.md#runtime-youtube-download-e2e-check)). If a
runtime E2E check cannot be run in the current environment, record the reason in
the final work summary and make clear which risk remains unverified.

For local asset runtime E2E, follow the [Runtime Dependencies](../assets/README.md#runtime-dependencies)
guidance for media-tool installation and readiness verification. A stale
`yt-dlp` commonly appears as YouTube-side HTTP 400 / 403 failures during
`uv run e2e youtube`.

See the [Assets Guide runtime dependency guidance](../assets/README.md#runtime-dependencies)
for the required Node runtime and EJS solver diagnostic procedure; an HTTP 400
/ 403 status alone does not distinguish the causes.

## Runtime Check Helper

`asset_runtime_check.py` is a manual runtime-check helper under `src/fast_domain/assets/manual_tests/`, not a pytest replacement.

Use it when you need to confirm environment-dependent behavior that is awkward to prove in regular tests, for example:

- standalone SQLite bootstrap
- real `ffprobe` resolution from `PATH`
- local verify and purge behavior against a real runtime setup

Recommended standalone flow:

```bash
uv run python -m fast_domain.assets.manual_tests.asset_runtime_check bootstrap
uv run python -m fast_domain.assets.manual_tests.asset_runtime_check info
uv run python -m fast_domain.assets.manual_tests.asset_runtime_check list
```

Notes:

- the helper defaults to `fast_domain.config_hook:hook_config_runtime_check` when the normal project hook is active
- `bootstrap` uses `Base.metadata.create_all()` for a local confirmation DB and is not a migration substitute
- if `list`, `verify`, or `purge` fails because the DB or schema is missing, the helper now tells you to run `bootstrap`

## API Runtime E2E Scripts

Use `src/fast_domain/scripts/` for runtime checks that must talk to a running
API server and exercise real external/runtime tools.

Current scripts:

- `uv run e2e all`
- `uv run e2e youtube`
- `uv run e2e video --cases all`
- `python -m fast_domain.scripts.youtube_asset_download_e2e`
- `python -m fast_domain.scripts.video_asset_verification_e2e`

Prefer `uv run e2e ...` for agent-driven checks because it orchestrates the
server lifecycle and admin login setup. The direct `python -m ...` commands are
kept for cases where a downstream project already manages the runtime server.
They only log in at `--base-url` (no server start, no admin creation), and their
login never follows redirects.

`video_asset_verification_e2e` verifies the generic assets contract for real
multipart uploads, `assets.verify`, media delivery, soft delete, and purge. It
can generate small fixture files with `ffmpeg`, or consume an explicit
`--fixture-dir` supplied by a downstream project.

Keep pytest coverage focused on pure helper behavior for these scripts. The
real upload / ffprobe / server checks should remain manual runtime checks.

The orchestrator's credential safety rules are the exception: they are covered by
unit tests in `tests/unit_tests/scripts/test_run_e2e_script.py` against a stub
listener on `127.0.0.1` port 0. A test that needs "a server already answering"
must bind an ephemeral port and pass that base URL; never bind the configured
server port, because a runtime E2E run may be using it.

## Related Pages

- [Testing README](./README.md)
- [Basic Testing](./basic_testing.md)
- [Async Testing](./async_testing.md)
- [Assets Guide](../assets/README.md)
- [yt-dlp Execution Layer](../ytdlp/README.md)
