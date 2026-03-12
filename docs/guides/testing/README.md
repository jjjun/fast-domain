# Fast Domain Testing Guide

This directory documents the testing rules used in `fast-domain`.

## Reading Order

1. Read [basic_testing.md](./basic_testing.md) first.
2. Read [async_testing.md](./async_testing.md) when the target code uses async repositories or async services.
3. Read [assets_testing.md](./assets_testing.md) when working on `fast_domain.assets`.
4. Use [repository_pattern_guide.md](../repository_pattern_guide.md) as background when the repository pattern choice affects the test design.

## What Each Page Covers

- [basic_testing.md](./basic_testing.md)
  Covers the overall Unit Test vs Integration Test split, fixture usage, factory usage, and mock vs real DB decisions.
- [async_testing.md](./async_testing.md)
  Covers async test patterns, async repository setup, and transaction-aware async testing.
- [assets_testing.md](./assets_testing.md)
  Covers the assets-specific test split, metadata patching rules, serializer vs API responsibilities, and current best practices.

## Quick Decision Rules

Use unit tests when you are testing:

- strategy validation logic
- service branching and error handling
- serializer output
- identity normalization or duplicate checks

Use integration tests when you are testing:

- endpoint request and response contracts
- real DB persistence
- file upload behavior
- purge behavior
- model relationships and cascade delete behavior

## Common Fixtures

- `db_test`
  For sync DB integration tests
- `async_db_test`
  For async DB integration tests
- `test_config`
  For config-aware tests
- `auth_client_factory`
  For authenticated API tests
- `assets_api_client`
  For `/assets` endpoint tests

## Common Commands

```bash
poetry run pytest -v
poetry run pytest --cov
poetry run pytest tests/unit_tests/ -v
poetry run pytest tests/integration_tests/ -v
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
```

## Related Guides

- [Basic Testing](./basic_testing.md)
- [Async Testing](./async_testing.md)
- [Assets Testing](./assets_testing.md)
- [Decorators Guide](../decorators/README.md)
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md)

Last updated: 2026-03-12
