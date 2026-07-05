# fast-domain project profile

## Responsibilities

fast-domain owns the reusable FastAPI domain framework used by application
projects. It provides domain-oriented route registration, CRUD endpoint
decorators, authentication integration, invoke task integration, background task
tracking, asset/file helpers, runtime info routes, lifecycle hooks, and testing
utilities around FastAPI applications. Changes belong here when they affect the
framework behavior that applications consume.

## Tech stack

- Python 3.12+ package managed with `uv`.
- FastAPI framework code under `src/fast_domain`.
- SQLAlchemy/Alembic-backed integration fixtures and migrations for framework
  tests.
- `pytest` unit and integration tests under `tests/`.
- Invoke task integration and guides under `docs/guides`.

## Public surface

- FastAPI route/decorator helpers for CRUD, auth, files, assets, info, and SSE.
- Domain/feature declaration and automatic registration conventions.
- Invoke task loading, tracked task execution, and task-log API integration.
- Testing fixtures and utilities for FastAPI apps built on the framework.
- Configuration hook support for applications using `CONFIG_HOOK`.

## Example in-scope requests

- "Add a new CRUD decorator option used by FastAPI domains."
- "Expose runtime info for a framework-level service."
- "Improve auth integration shared by all fast-domain applications."
- "Add framework tests for lifecycle hook registration."

## Example out-of-scope requests

- Application-specific domain models, endpoints, or migrations in mine-py.
- Generic database repository primitives owned by repom.
- Generic config/logging helpers owned by basekit.
- Issue workflow client or proposal behavior owned by issuekit.
