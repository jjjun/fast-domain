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

For `youtube` and `link` create flows, patch the async metadata path used by the strategy.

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

Tests should assert that old failed records are selected, recent/maxed/disabled records are skipped, and `force=True` includes otherwise skipped failed records. Also assert that reaching `max_retries` does not set a disabled timestamp.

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
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
```

## Runtime Check Helper

`asset_runtime_check.py` is a manual runtime-check helper under `src/fast_domain/assets/manual_tests/`, not a pytest replacement.

Use it when you need to confirm environment-dependent behavior that is awkward to prove in regular tests, for example:

- standalone SQLite bootstrap
- real `ffprobe` resolution from `PATH`
- local verify and purge behavior against a real runtime setup

Recommended standalone flow:

```bash
poetry run python -m fast_domain.assets.manual_tests.asset_runtime_check bootstrap
poetry run python -m fast_domain.assets.manual_tests.asset_runtime_check info
poetry run python -m fast_domain.assets.manual_tests.asset_runtime_check list
```

Notes:

- the helper defaults to `fast_domain.config_hook:hook_config_runtime_check` when the normal project hook is active
- `bootstrap` uses `Base.metadata.create_all()` for a local confirmation DB and is not a migration substitute
- if `list`, `verify`, or `purge` fails because the DB or schema is missing, the helper now tells you to run `bootstrap`

## Related Pages

- [Testing README](./README.md)
- [Basic Testing](./basic_testing.md)
- [Async Testing](./async_testing.md)
- [Assets Guide](../assets/README.md)
