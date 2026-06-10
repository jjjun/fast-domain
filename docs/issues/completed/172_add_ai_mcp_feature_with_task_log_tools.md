---
id: 172
status: completed
priority: medium
created: 2026-06-10
completed: 2026-06-10
stage: done
title: Add ai feature exposing an in-process MCP server with read-only task log tools
---

# Issue #172: Add ai feature exposing an in-process MCP server with read-only task log tools

## Problem

There is no way for an AI agent (for example Claude Code or a downstream
mine-py agent) to investigate task execution history programmatically. Task
execution is persisted as `TaskLog` rows (see
`docs/guides/invoke/tracked_task.md`), and the only structured access today is
the REST API under `fast_domain.invoke.api`. An AI agent investigating "why did
this task family fail" has to be handed raw HTTP, with no agent-native tool
surface.

We want an AI integration layer that exposes task log investigation as MCP
tools, and that can later be extended with mine-py specific tools without
forking fast-domain. mine-py is the sole downstream consumer, so the tool
contract can be decided for mine-py alone.

This issue establishes the foundation only:

- a new `ai` feature that mounts an MCP server in-process on the FastAPI app
- a tool discovery mechanism that mirrors the existing dynamic package
  resolution used by `assets`
- a first set of read-only task log tools that reuse the existing invoke
  service and repository layers

Mutation tools (re-running tasks, etc.) and mine-py specific tools are
explicitly out of scope and become follow-up issues.

## Proposed Solution

Add an `ai` feature to fast-domain following the existing Feature Declaration
pattern, with these properties:

1. The MCP server runs in-process and is mounted on the FastAPI application as
   an ASGI sub-app using MCP streamable HTTP transport. This reuses the existing
   repom session management, config_hook resolution, and auth dependencies
   instead of standing up a second process. Standalone stdio transport is
   intentionally not implemented in this issue.

2. MCP tools are thin presentation adapters. They do not access repositories
   directly. They call the existing invoke service and repository layers
   (`fast_domain.invoke.service`, `fast_domain.invoke.repository`) and reuse the
   existing `TaskLog` serialization (`to_dict()`), so filtering and serialization
   logic is not duplicated between REST and MCP.

3. Tool registration is extensible. A `@mcp_tool(...)` decorator registers tool
   definitions (name, description, input schema, handler) into a module-level
   registry. The `ai` feature imports every package listed in
   `config.ai.tool_packages` at setup time, which triggers registration as a
   side effect. This mirrors the dynamic `assets.task_packages` resolution and
   lets mine-py add tools by setting `config.ai.tool_packages` in its
   `config_hook` without changing fast-domain.

4. The feature is enable/disable controlled by `config.ai.enable`, like every
   other feature, and is off by default.

### Feature declaration

Add one declaration to `DEFAULT_FEATURE_DECLARATIONS` in
`src/fast_domain/feature_registry.py`, using the all-dynamic `assets` style for
the router path:

```python
FeatureDeclaration(
    name="ai",
    enabled_attr="ai.enable",
    router_path_attr="ai.router_path",
)
```

Tool package discovery is performed by the `ai` feature itself by reading
`config.ai.tool_packages` directly. Do not add a new generic field to the shared
`FeatureDeclaration` dataclass for tool packages; keep that contract unchanged.

### Config

Add an `AiConfig` dataclass to `src/fast_domain/config.py` and wire it into
`FastDomainConfig`:

```python
@dataclass
class AiConfig:
    enable: bool = False
    router_path: str = "fast_domain.ai.api"
    mount_path: str = "/mcp"
    tool_packages: list[str] = field(default_factory=list)
    expose_builtin_task_log_tools: bool = True
```

`fast_domain.ai.api` always registers the built-in task log tools when
`expose_builtin_task_log_tools` is true, then imports each package in
`tool_packages` so downstream tools register themselves.

### Built-in read-only task log tools (initial set)

All read-only. Each tool calls the invoke service/repository layer and returns
the existing serialized shapes:

- `list_task_logs`: list recent task logs with the same filter semantics the
  REST endpoint already supports (task name, status, exact-name and
  pattern-based exclusion, pagination). Reuse `TaskLogFilterParams` and
  `TaskLogRepository` rather than re-deriving filters.
- `get_task_log`: fetch a single task log by id, including `message` and
  `option_json["traceback"]` for error investigation.
- `summarize_task_log_failures`: given an optional task-name filter and time or
  count window, return counts grouped by `status` and `error_type` so an agent
  can triage a noisy task family. Implement on top of the repository; do not add
  a new ad-hoc query path that bypasses it.

## Impact

- `src/fast_domain/feature_registry.py` (new `ai` declaration)
- `src/fast_domain/config.py` (`AiConfig`, `FastDomainConfig.ai`)
- New package `src/fast_domain/ai/`:
  - `registry.py` (`@mcp_tool` decorator + tool registry)
  - `server.py` (MCP server construction + streamable HTTP ASGI app)
  - `api/` (router that mounts the MCP ASGI app at `config.ai.mount_path`)
  - `tools/task_logs.py` (built-in read-only tools)
- Reuses `src/fast_domain/invoke/service.py`,
  `src/fast_domain/invoke/repository.py`,
  `src/fast_domain/invoke/schemas.py` (`TaskLogFilterParams`),
  `src/fast_domain/invoke/models.py` (`TaskLog`, `TaskStatus`)
- New dependency on an MCP server library (see Open Questions)
- New guide `docs/guides/ai/README.md` describing the feature, config, mount
  path, and how downstream repos register tools via `config.ai.tool_packages`
- `docs/guides/README.md` and `docs/guides/feature/feature_declaration_guide.md`
  updated to list the `ai` feature

## Implementation Plan

1. Choose and pin the MCP server library (see Open Questions) and add it as a
   dependency, ideally behind an optional extra so installs without AI stay
   lean.
2. Add `AiConfig` to `config.py` and the `ai` field on `FastDomainConfig`,
   defaulting `enable=False`.
3. Add the `ai` `FeatureDeclaration` to `feature_registry.py` using
   `router_path_attr="ai.router_path"`.
4. Implement `fast_domain/ai/registry.py`: a `ToolDefinition` dataclass, a
   module-level registry, and an `@mcp_tool(name, description, input_schema)`
   decorator that registers the wrapped handler. Registration must be
   idempotent so re-importing a tool package does not duplicate entries.
5. Implement `fast_domain/ai/server.py`: build the MCP server from the registry,
   bridge each `ToolDefinition` to an MCP tool, and expose a streamable HTTP
   ASGI app.
6. Implement `fast_domain/ai/api/`: a router/setup that, when the feature is
   enabled, (a) registers built-in tools when
   `expose_builtin_task_log_tools` is true, (b) imports every package in
   `config.ai.tool_packages` to trigger downstream registration, and (c) mounts
   the MCP ASGI app at `config.ai.mount_path`. Apply the existing auth
   dependency to the mount so access is controlled consistently with the REST
   API.
7. Implement `fast_domain/ai/tools/task_logs.py` with `list_task_logs`,
   `get_task_log`, and `summarize_task_log_failures`, each delegating to the
   invoke service/repository and returning existing serialized shapes. No direct
   repository instantiation inside the tool handler beyond the standard
   `create_repository_instance` / session pattern already used by the REST
   layer.
8. Add `docs/guides/ai/README.md` and update `docs/guides/README.md` and the
   feature declaration guide to mention the `ai` feature and the
   `config.ai.tool_packages` extension point.

## Test Plan

- Unit: registry registration is idempotent and `@mcp_tool` yields a
  `ToolDefinition` with the expected name, description, and schema.
- Unit: built-in task log tools call the invoke service/repository and return
  the same serialized shape as the REST layer for equivalent filters (assert
  parity against `TaskLog.to_dict()`), including the error-investigation fields
  (`message`, `option_json["traceback"]`).
- Unit: `summarize_task_log_failures` groups by `status` and `error_type`
  correctly for a seeded set of task logs.
- Integration: with `config.ai.enable=True`, the MCP ASGI app is mounted at
  `config.ai.mount_path`; with `enable=False` it is absent. Tool discovery
  imports packages listed in `config.ai.tool_packages` and a fake downstream
  package's tool appears in the registry.
- Integration: the mount enforces the auth dependency (unauthorized access is
  rejected) consistent with the REST API.
- Choose unit vs integration placement per `docs/guides/testing/README.md`.
- Run `uv run pytest tests/unit_tests/ai -v` and the relevant integration
  tests.
- Run `uv run issuekit check-encoding`.
- Run `issuekit validate`.

## Open Questions

- MCP library choice: the official `mcp` Python SDK (streamable HTTP, ASGI
  mountable) is the default recommendation; `fastmcp` is an acceptable
  alternative if it mounts more cleanly on the existing FastAPI app. The
  implementer should pick one and pin it. This decision should be settled before
  step 5.
- Whether the auth dependency for the MCP mount should be the same as the REST
  default or a dedicated scope/role for AI agents. Default to the existing auth
  dependency unless the implementer finds a concrete reason to separate it.

## Out Of Scope (follow-ups)

- Mutation tools (re-running or enqueuing tasks via MCP).
- Standalone stdio MCP transport for local-only agents.
- mine-py specific domain tools (these live in mine-py and register through
  `config.ai.tool_packages`).

## Related Resources

- `docs/guides/invoke/tracked_task.md` (TaskLog persistence and fields)
- `docs/guides/feature/feature_declaration_guide.md` (feature pattern, `assets`
  dynamic resolution model this follows)
- `docs/guides/repository_pattern_guide.md` (repository instantiation)
- `src/fast_domain/invoke/service.py`, `src/fast_domain/invoke/repository.py`
- Downstream consumer: mine-py (sole consumer; tool contract decided for it)

## Handoff

- Summary: Implemented the ai feature: an in-process MCP server mounted as a streamable HTTP ASGI sub-app, off by default via config.ai.enable.

Key pieces:
- feature_registry: added ai FeatureDeclaration using router_path_attr=ai.router_path (no new shared FeatureDeclaration field).
- config: added AiConfig (in fast_domain/ai/config.py, following the per-feature config pattern like AssetConfig/InfoConfig) and wired FastDomainConfig.ai.
- ai/registry.py: @mcp_tool decorator + module-level registry; registration is idempotent (keyed by name).
- ai/server.py: bridges the library-agnostic registry to a low-level mcp Server, exposes a stateless streamable-HTTP (json_response) ASGI app, and owns the session-manager task group via mcp_session_lifespan. Sync tool handlers are offloaded to a worker thread.
- ai/api: registers built-in tools, imports config.ai.tool_packages (assets-style dynamic discovery), and mounts the auth-guarded ASGI app at config.ai.mount_path via ai_lifespan. Mounting is done on the app (not via include_router, which drops Starlette Mounts) and wired through load_lifecycle_hooks when config.ai.enable.
- ai/api/auth_guard.py: ASGI guard applying the same admin role as the REST task endpoints, reusing the JWT strategy + user manager. It resolves the user via the app's get_async_db_session override when present (so tests sharing a rolled-back tx work) and a fresh repom async session otherwise. Enforces only when config.auth.enable.
- ai/tools/task_logs.py: list_task_logs, get_task_log, summarize_task_log_failures delegating to TaskLogRepository/TaskLogFilterParams and returning TaskLog.to_dict() (REST parity, incl. message and option_json[traceback]).

Dependency: official mcp SDK pinned under an optional [ai] extra (mcp>=1.2.0; resolved 1.27.2).

Docs: new docs/guides/ai/README.md; updated docs/guides/README.md and feature_declaration_guide.md.

Tests: tests/unit_tests/ai (registry idempotency + tool parity/grouping) and tests/integration_tests/ai (mount present/absent, auth 401/403/200, tool_packages discovery). Also updated test_lifecycle_hooks mock-config tests to set ai.enable=False (mirrors how arq/tasks flags are set).

Verification:
- uv run pytest tests/unit_tests/ai tests/integration_tests/ai -v: 19 passed.
- uv run pytest --no-cov: 1171 passed, 11 skipped (no regressions).
- uv run issuekit check-encoding: passed. issuekit validate: passed (0 warnings).
- ruff check on new files: passed.

Note for reviewer: AiConfig lives in fast_domain/ai/config.py (imported into config.py) rather than literally inside config.py, to match the established per-feature config pattern. Mounting is performed on the app via a lifespan rather than a discovered APIRouter because FastAPI include_router drops Starlette Mount routes (verified); documented in the ai guide. summarize_task_log_failures reuses repo._build_filters to combine the task-name filter with an optional created_at window without re-deriving filters.

Runtime E2E (video/youtube) not run: no assets/ffprobe/yt-dlp code was touched, so it is out of scope for this change.
- Branch: `main`
- Commit: `232c519e8074332733c6b55ae6184651f0b2ae48`

**Completed**: 2026-06-10

## Completion Notes

- Approved by codex.
- Verification: `Reviewed commit 232c519 against the issue. Verified: ai FeatureDeclaration added with router_path_attr=ai.router_path (no new shared-dataclass field); AiConfig in fast_domain/ai/config.py wired into FastDomainConfig, off by default; @mcp_tool registry is idempotent (keyed by name); server.py bridges the registry to a low-level mcp Server as a stateless streamable-HTTP ASGI app with sync handlers offloaded to a worker thread; ai_lifespan registers built-in tools, imports config.ai.tool_packages (assets-style discovery), and mounts the auth-guarded app at config.ai.mount_path; auth_guard enforces the REST-equivalent admin role only when auth is enabled; task_logs tools delegate to TaskLogRepository/TaskLogFilterParams and return TaskLog.to_dict() with REST parity including option_json[traceback]. Confirmed repom BaseRepository exposes find(params/filters, **kwargs), count_by_params, get_by_id. Confirmed router discovery treats fast_domain.ai.api as a no-op (no router attribute) so enabling the feature does not break startup; the real mount is via the lifespan. mcp pinned under optional [ai] extra. Ran: uv run pytest tests/unit_tests/ai tests/integration_tests/ai tests/unit_tests/test_lifecycle_hooks.py -> 27 passed; issuekit validate -> passed (0 warnings); uv run issuekit check-encoding -> passed.`
