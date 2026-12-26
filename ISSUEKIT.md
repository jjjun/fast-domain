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
- SQLAlchemy models and test fixtures. Alembic revisions are packaged under
  `src/fast_domain/alembic/versions`, and downstream projects apply them to
  their own databases.
- `pytest` unit and integration tests under `tests/`.
- Invoke task integration and guides under `docs/guides`.

## Public surface

- FastAPI route/decorator helpers for CRUD, auth, files, assets, info, and SSE.
- Domain/feature declaration and automatic registration conventions.
- Invoke task loading, tracked task execution, task-log APIs, and optional arq
  worker integration.
- Testing fixtures and utilities for FastAPI apps built on the framework.
- Configuration hook support for applications using `CONFIG_HOOK`.
- MCP support in `fast_domain.ai`: the `fast-domain-mcp` stdio server, and
  guarded streamable HTTP MCP mounts in the FastAPI app (the default mount at
  `config.ai.mount_path` and the extra mounts in `config.ai.mounts`). A mount
  can accept access tokens of an external IdP through its `external_auth`
  setting.
- MCP tool and resource registration (`@mcp_tool`, `@mcp_resource`, and
  toolsets), the built-in read-only tools for task and error log inspection,
  and the `ai.doctor` diagnostic task.
- Error log capture and agent-safe error log views.
- Packaged Alembic revisions for the fast-domain tables, and the
  `fast_domain.alembic` helpers (`NAMESPACE`, `upgrade`, `current`, `heads`,
  `schema_drift`, and others) that downstream projects use to apply and check
  them.
- Work claim helpers in `fast_domain.work_claims` (`WorkClaimMixin`,
  `WorkClaimSpec`, and functions such as `try_claim` and `claim_next`) for rows
  in consumer-owned job tables.
- Egress profiles that control outbound HTTP and networked subprocess proxy use.
- Production security checks that applications can run from their own scripts,
  tasks, or CI workflows.
- Optional install extras for auth, assets, database drivers, arq, AI/MCP,
  screenshots, and YouTube support.
- FastAPI-facing repom bridge helpers in `fast_domain.repom`: `BaseModelAuto`,
  `FilterParams.as_query_depends`, and `build_order_by_query_depends`.

## Example in-scope requests

- "Add a new CRUD decorator option used by FastAPI domains."
- "Expose runtime info for a framework-level service."
- "Improve auth integration shared by all fast-domain applications."
- "Add framework tests for lifecycle hook registration."

## Example out-of-scope requests

- Application-specific domain models, endpoints, or migrations in downstream
  projects such as mine-py.
- Generic database repository primitives owned by repom. The FastAPI-facing
  helpers listed above are owned by fast-domain.
- Generic config/logging helpers owned by basekit.
- Issue workflow client or proposal behavior owned by issuekit.
