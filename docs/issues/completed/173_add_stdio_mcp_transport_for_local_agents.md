---
id: 173
status: completed
priority: medium
created: 2026-06-11
completed: 2026-06-11
stage: done
title: Add a stdio MCP entrypoint for local-only agent task log investigation
---

# Issue #173: Add a stdio MCP entrypoint for local-only agent task log investigation

## Problem

Issue #172 added the `ai` feature: an in-process MCP server mounted on the
FastAPI app over streamable HTTP at `config.ai.mount_path` (`/mcp`), guarded by
an admin JWT via `fast_domain/ai/api/auth_guard.py`. That transport is the right
shape for a remote/shared MCP service, but it does not fit the actual local
investigation workflow we want to support now:

1. Operator SSHes into the Ubuntu host where the tasks actually ran.
2. Operator launches codex (desktop app or CLI) inside the project directory.
3. Operator asks the agent "what failed in the last 24h" and then drills into a
   specific task log id.

In an MCP client config, this workflow is expressed as a `command` the client
spawns (for example `uv run fast-domain-mcp`), and the client talks to that
process over stdio. That is a stdio transport, which the `ai` feature explicitly
does not implement yet (#172 listed "Standalone stdio MCP transport for
local-only agents" as an out-of-scope follow-up). The HTTP mount cannot serve
this flow because:

- It requires the FastAPI app to be running and reachable.
- It requires minting an admin JWT, which is pointless for a process the local
  operator already spawned with their own OS credentials.

We want the simplest thing that lets a local agent investigate the local task
log database. The retrieval surface is already done (the three built-in
read-only task log tools); only the transport is missing.

## Proposed Solution

Add a standalone stdio entrypoint that reuses the existing, transport-agnostic
MCP server core and tool registry. Do not touch the HTTP mount, do not add a new
auth mechanism, and do not add any task-tracking state.

Key facts that make this small:

- `fast_domain.ai.server.build_mcp_server()` already returns a low-level MCP
  `Server` that is transport-agnostic. The HTTP path wraps it in a
  `StreamableHTTPSessionManager`; the stdio path wraps the same server in the
  MCP SDK's stdio transport. Sync tool handlers are already offloaded to a worker
  thread inside `build_mcp_server`'s `_call_tool`, so that is reused unchanged.
- `fast_domain.ai.api.register_ai_tools(cfg)` already performs built-in tool
  registration plus `config.ai.tool_packages` discovery (import side effect).
  The stdio entrypoint reuses it, so the downstream extension point (mine-py
  registering tools via `config_hook`) works identically over stdio.
- The built-in tools in `fast_domain/ai/tools/task_logs.py` acquire their DB
  session via `repom.database.get_reusable_sync_transaction()`, which is a
  standalone sync transaction and does NOT depend on the FastAPI app or its
  request-scoped session override. Importing `fast_domain.config` runs
  `CONFIG_HOOK` and `config.init()`, which configures the repom engines. So DB
  access works in a plain process with no app lifecycle.

### Transport and trust model

- stdio process = local trust. The operator spawned it with their own
  credentials inside the project directory, so it is already inside the trust
  boundary. Do NOT apply the admin JWT guard (`AuthGuardASGIApp`) to the stdio
  path; that guard stays HTTP-mount-only.
- The "auth/connection" values the operator may need are DB connection settings,
  not user authentication. These are already handled by the existing repom
  runtime env overrides documented in `docs/guides/config_hook.md`
  (`REPOM_DATABASE_URL`, `DB_TYPE`, etc.) and `CONFIG_HOOK`. Reuse them; do not
  invent a new env mechanism. When codex runs `uv run fast-domain-mcp` from the
  project directory, it inherits the project's own config and connects to the
  same local task log database with zero extra env in the common case.

### Enable gating

The stdio entrypoint registers tools unconditionally and does NOT require
`config.ai.enable == True`. Launching the process is itself the explicit opt-in;
gating it on the HTTP-mount enable flag would be surprising. (`config.ai.enable`
continues to gate only the HTTP mount and its lifespan.) The entrypoint still
reads `config.ai.expose_builtin_task_log_tools` and `config.ai.tool_packages` so
the built-in and downstream tool sets match the HTTP path.

### Entrypoint

Add `src/fast_domain/ai/stdio.py` exposing a `main()` that:

1. Imports `fast_domain.config` (this triggers `CONFIG_HOOK` + `config.init()`),
   then resolves `cfg = config`.
2. Calls `register_ai_tools(cfg)` to register built-in tools and import
   `config.ai.tool_packages`.
3. Builds the server with `build_mcp_server()` and runs it over the MCP SDK's
   stdio transport (`mcp.server.stdio.stdio_server`), driving it with
   `anyio.run(...)`.

Register it as a console script in `pyproject.toml` so the MCP client config can
spawn it:

```toml
[project.scripts]
fast-domain-mcp = "fast_domain.ai.stdio:main"
```

Example MCP client (codex) server config:

```json
{
  "command": "uv",
  "args": ["run", "fast-domain-mcp"],
  "env": {
    "CONFIG_HOOK": "mine_py.config_hook:hook_config"
  }
}
```

`env` is optional. For fast-domain itself the built-in task log tools work with
no env. For a downstream repo (mine-py), setting `CONFIG_HOOK` lets the hook
declare `config.ai.tool_packages`, so the same stdio binary exposes that repo's
tools without forking.

## Impact

- `pyproject.toml`: add the `fast-domain-mcp` console script. The stdio
  entrypoint depends on the `mcp` SDK, which is already pinned under the optional
  `[ai]` extra; document that `uv sync --extra ai` is required to use it.
- New file `src/fast_domain/ai/stdio.py` (the stdio runner + `main()`).
- Reuses, without modification:
  - `src/fast_domain/ai/server.py` (`build_mcp_server`)
  - `src/fast_domain/ai/api/__init__.py` (`register_ai_tools`)
  - `src/fast_domain/ai/registry.py` (the shared registry / `@mcp_tool`)
  - `src/fast_domain/ai/tools/task_logs.py` (built-in read-only tools)
- `docs/guides/ai/README.md`: add a "stdio transport (local agents)" section
  describing the entrypoint, the `uv run fast-domain-mcp` client config, the
  local trust model (no JWT), and that DB selection is via the existing repom
  env overrides / `CONFIG_HOOK`. Update the existing note that says stdio is "not
  implemented in this feature" to point at this entrypoint.

## Out Of Scope

- Any change to the HTTP mount, its lifespan, or `auth_guard.py`.
- Mutation tools (re-running / enqueuing tasks).
- Any persistent "which task logs has the agent already investigated" tracking
  system. Tools stay read-only and stateless; investigation state lives in the
  agent's own session. If persistence is ever needed it can be added later as a
  tag/flag on task logs.
- mine-py specific domain tools (these live in mine-py and register through
  `config.ai.tool_packages`, unchanged by this issue).

## Implementation Plan

1. Implement `src/fast_domain/ai/stdio.py`:
   - `async def _run_stdio() -> None`: open `stdio_server()`, build the server
     with `build_mcp_server()`, and run
     `server.run(read_stream, write_stream, server.create_initialization_options())`.
   - `def main() -> None`: import/resolve `config`, call
     `register_ai_tools(config)`, then `anyio.run(_run_stdio)`.
   - Keep this module free of FastAPI/ASGI imports; depend only on the MCP SDK,
     the registry, and `register_ai_tools` / `build_mcp_server`.
2. Add the `fast-domain-mcp` console script to `pyproject.toml`.
3. Update `docs/guides/ai/README.md` with the stdio section and correct the
   existing "stdio not implemented" note.
4. Verify a local smoke run: `uv run fast-domain-mcp`, send a JSON-RPC
   `initialize` + `tools/list` on stdin, and confirm `list_task_logs`,
   `get_task_log`, and `summarize_task_log_failures` are listed.

## Test Plan

- Unit: drive the server in-process over the MCP SDK's in-memory client/server
  stream pair (the same `build_mcp_server()` used by the stdio entrypoint).
  Assert `tools/list` returns the three built-in tools and that calling
  `summarize_task_log_failures` against seeded task logs returns the expected
  grouped counts. This keeps the test transport-level without spawning a
  subprocess. Place per `docs/guides/testing/README.md`.
- Unit: `register_ai_tools` discovery is exercised by the stdio path the same as
  the HTTP path: with a fake `config.ai.tool_packages` entry, the fake tool
  appears in the registry after `register_ai_tools` runs. (May already be covered
  by #172's discovery test; assert parity rather than duplicating if so.)
- Manual/smoke: `uv sync --extra ai` then `uv run fast-domain-mcp`, perform a
  JSON-RPC `initialize` + `tools/list` handshake over stdio and confirm the tool
  list. Record the result in the handoff.
- Run `uv run pytest tests/unit_tests/ai -v` and any touched integration tests.
- Run `uv run issuekit check-encoding`.
- Run `issuekit validate`.

## Related Resources

- `docs/guides/ai/README.md` (current `ai` feature: HTTP mount, registry,
  tool_packages extension point)
- `docs/guides/config_hook.md` (repom runtime env overrides: `REPOM_DATABASE_URL`,
  `DB_TYPE`, `CONFIG_HOOK`)
- `src/fast_domain/ai/server.py` (`build_mcp_server`, transport-agnostic core)
- `src/fast_domain/ai/api/__init__.py` (`register_ai_tools`)
- `src/fast_domain/ai/tools/task_logs.py` (built-in read-only tools using
  `get_reusable_sync_transaction`)
- Issue #172 (foundation; listed stdio as an out-of-scope follow-up)
- Downstream consumer: mine-py (sole consumer; adds tools via
  `config.ai.tool_packages`)

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-11

## Completion Notes

- Approved by claude.
- Verification: `Reviewed codex's implementation of #173 against the issue scope.

Code (matches issue exactly, no deviation):
- src/fast_domain/ai/stdio.py: new standalone entrypoint. _run_stdio() builds the shared transport-agnostic build_mcp_server() and runs it over mcp.server.stdio.stdio_server; main() calls register_ai_tools(config) then anyio.run(_run_stdio). No FastAPI/ASGI imports, reuses the existing registry + server core, no admin JWT (local-trust), does not gate on config.ai.enable. Correct per design.
- pyproject.toml: added console script fast-domain-mcp = "fast_domain.ai.stdio:main" under [project.scripts]. mcp SDK already pinned under the optional [ai] extra.
- tests/unit_tests/ai/test_stdio.py: drives the server over the SDK in-memory client/server stream pair (no subprocess) asserting the three built-in tools list and a registered sync tool round-trips; plus a main() unit test asserting register order. Uses an autouse fixture that snapshots/restores the module-level registry (registry.clear_registry() confirmed present in registry.py).
- HTTP mount, auth_guard, and task-tracking state untouched (confirmed via diff). No mutation tools.

Verification run by reviewer:
- uv run pytest tests/unit_tests/ai -v -> 14 passed.
- uv run pytest tests/integration_tests/ai -q -> 8 passed (HTTP mount / auth / discovery regression clean).
- uv run issuekit check-encoding -> passed.
- issuekit validate -> passed (171 files, 0 warnings).

Reviewer fix applied: codex rewrote docs/guides/ai/README.md from Japanese to English (it hit a Windows mojibake wall editing the Japanese file and switched languages). The rest of docs/guides/ is Japanese and CLAUDE.md requires recovering mojibake as Japanese UTF-8, so the reviewer restored the guide to Japanese while preserving codex's new content (two-transport framing, stdio section, local-trust model, CONFIG_HOOK/REPOM_DATABASE_URL DB-selection notes, downstream tools, Config Hook Guide link). Re-ran check-encoding after the restore -> passed. Net guide diff is now +68/-19 (additions for the stdio material) rather than a full-file language swap.`
