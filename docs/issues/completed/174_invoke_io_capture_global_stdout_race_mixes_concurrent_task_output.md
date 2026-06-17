---
id: 174
status: completed
priority: high
created: 2026-06-17
completed: 2026-06-17
stage: done
title: invoke io_capture global stdout swap mixes concurrent task output
---

# Issue #174: invoke io_capture global stdout swap mixes concurrent task output

## Problem

mine-py reported (proposal mine-py#0@aba10e4e) that production TaskLog records
contain stdout from unrelated cron tasks when several ARQ cron jobs run in the
same minute inside one worker process. Confirmed examples from mine-py:

- ani-wiki.save-list messages begin with output from
  ani-video.request-title-readings ("Ani Video Title Reading Agent Summary").
- voicescript.process-pending-voices messages contain
  "crawl_detail_failed_batch" from ani-dani/ani-niconico detail retry tasks.
- ani-video.request-master-duplicate-checks messages contain
  "Agent Request Cleanup Summary" from agent.cleanup-requests.

This is a fast-domain bug at the invoke/arq execution boundary, not a mine-py
domain bug.

Root cause: `capture_io` in
[src/fast_domain/invoke/io_capture.py](../../../src/fast_domain/invoke/io_capture.py)
captures output by reassigning the **process-global** `sys.stdout` and
`sys.stderr` to per-call buffers, and restores them in `finally`.

The arq worker runs each invoke task in a separate thread:
[src/fast_domain/arq/invoke_bridge.py](../../../src/fast_domain/arq/invoke_bridge.py)
wraps both cron jobs (`create_invoke_cron_task`) and on-demand jobs
(`create_invoke_job_task`) in `asyncio.to_thread(execute_task_object, ...)`.
arq runs jobs concurrently (no `max_jobs` override, so the default of 10
applies). When two or more jobs overlap:

1. Thread A enters `capture_io`, sets `sys.stdout = bufferA`.
2. Thread B enters `capture_io`, sets `sys.stdout = bufferB`.
3. Because `sys.stdout` is a single global, A's `task.body` `print()` calls now
   write into bufferB (whichever buffer is currently installed).
4. On exit each thread restores the `original_stdout` it captured on entry, but
   that "original" may already be a sibling's buffer, so restoration is also
   corrupted.

Net effect: `execute_task_object` records the wrong buffer into
`TaskLog.message` via `captured.get_combined()`, mixing concurrent task output.
Same-minute cron scheduling makes this most visible, but the on-demand API path
(`execute_invoke_task` -> arq `invoke_job_runner`) shares the same defect.

## Proposed Solution

Stop swapping global streams per execution. Make capture isolated per concurrent
execution context:

- Install a single process-global dispatching proxy for `sys.stdout` and
  `sys.stderr` once, and route each `write`/`flush` to a per-execution buffer
  selected through a `contextvars.ContextVar`. `asyncio.to_thread` copies the
  current context into the worker thread (`copy_context().run`), so each job's
  ContextVar buffer stays isolated across the concurrent threads.
- When no capture buffer is active in the current context, the proxy passes
  through to the real underlying stream (and tees in CLI mode), preserving
  current behavior outside captured regions.
- `capture_io` then only sets/resets the ContextVar token (create buffer on
  enter, reset on exit) instead of reassigning `sys.stdout`/`sys.stderr`.

Constraints to preserve (do not regress):

- `tee=True` CLI behavior used by `TrackedExecutor`
  ([src/fast_domain/invoke/executor.py](../../../src/fast_domain/invoke/executor.py)).
- `_Tee.isatty()` / `fileno()` delegation added in issue #119 (TTY color
  detection must still work).
- `UnicodeEncodeError` backslashreplace fallback in the proxy's `write`.

`threading.local` is a viable simpler alternative for the thread path alone
(each `execute_task_object` runs fully synchronously in one worker thread, no
awaits inside `task.body`), but `contextvars` also covers the in-process
`TrackedExecutor` CLI path and any future non-threaded reuse, so prefer
`contextvars` with passthrough.

## Impact

- src/fast_domain/invoke/io_capture.py (capture mechanism rewrite)
- src/fast_domain/invoke/service.py (consumer of capture_io; no signature change
  expected)
- src/fast_domain/invoke/executor.py (CLI tee consumer; verify unchanged)
- src/fast_domain/arq/invoke_bridge.py (concurrency entry point; reference only)
- Behavior: TaskLog.message for concurrent ARQ jobs records only the owning
  task's stdout/stderr.

## Implementation Plan

1. Read docs/guides/invoke/README.md and docs/guides/testing/README.md and
   confirm the guide vs current code before editing.
2. Replace global stream reassignment in `capture_io` with a context-scoped
   dispatch model: a module-level proxy installed once on `sys.stdout`/
   `sys.stderr`, plus a `ContextVar` holding the active `CapturedIO` buffer.
3. Move the existing `_Tee` responsibilities (tee write, isatty/fileno
   delegation, UnicodeEncodeError fallback) into the proxy, applied per active
   buffer; passthrough to the real stream when no buffer is active.
4. Keep `CapturedIO`, `capture_io(tee=...)`, and the values returned by
   `execute_task_object` (`stdout`, `stderr`, combined message) API-compatible.
5. Verify `TrackedExecutor` (CLI, main thread) and the arq worker (threaded)
   paths both work with the new model.

## Test Plan

- New regression test in tests/unit_tests/invoke/test_io_capture.py:
  run two (or more) `capture_io`/`execute_task_object` executions concurrently
  in threads, each printing a distinct marker, synchronized with a
  barrier/event to force interleaving; assert each captured buffer contains
  only its own marker and none of the sibling's output.
- Keep existing io_capture unit tests green (tee, isatty, fileno, unicode
  fallback from issue #119).
- Optional arq-level test exercising two cron runners via invoke_bridge to
  confirm TaskLog.message isolation end to end.
- Verification commands:
  - `uv run pytest tests/unit_tests/invoke/test_io_capture.py -q`
  - `uv run pytest tests/unit_tests/invoke -q`
- Per CLAUDE.md, runtime E2E is not required for this change (no assets /
  YouTube / ffprobe surface touched); note this in the completion report.

## Related Resources

- Proposal: docs/issues/incoming/mine_py__0__task_log_stdout_capture_mixes_concurrent_cron_output.md (mine-py#0@aba10e4e)
- src/fast_domain/invoke/io_capture.py
- src/fast_domain/invoke/service.py
- src/fast_domain/arq/invoke_bridge.py
- docs/issues/completed/119_invoke_tee_missing_isatty_breaks_color_detection.md
- docs/issues/completed/127_arq_invoke_refactoring_perf_security_compat.md

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-17

## Completion Notes

- Approved by claude.
- Verification: `Reviewed diff: capture_io now installs a single process-global _CaptureProxy on sys.stdout/sys.stderr and routes writes to a per-execution buffer via a contextvars.ContextVar, replacing the per-call global stream swap. Confirmed tee (CLI), isatty/fileno delegation (issue #119), and UnicodeEncodeError fallback are preserved. New regression test forces interleaving via a Barrier across two threads and asserts no cross-task output mixing. Ran: uv run pytest tests/unit_tests/invoke -q -> 121 passed; uv run issuekit check-encoding -> passed; uv run ruff check (io_capture.py + test) -> all checks passed. Implementation committed as dc5225e.`
