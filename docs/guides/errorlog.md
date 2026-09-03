# Error Log Guide

Enable structured request and internal error capture with
`config.errorlog.enable = True`. Internal WARNING-and-higher records are
captured only when their logger name starts with one of
`config.errorlog.capture_logger_prefixes`.

Each listed prefix is an attachment target for the handler; when an ancestor
and descendant are both configured, it attaches only to the ancestor to avoid
duplicate capture. Child logger records must propagate to that namespace for
capture to occur.

The default is `["fast_domain"]`, preserving capture of fast-domain logs only.
Applications can include their own logger namespace:

```python
def hook_config(config):
    config.errorlog.enable = True
    config.errorlog.capture_logger_prefixes = ["fast_domain", "myapp"]
    return config
```

An empty or unset prefix list falls back to `["fast_domain"]`; it does not
capture all application or third-party logs.

Do not configure a prefix that matches the logger used for error-log writer
failures. Writer failures are marked to prevent recursive capture, and keeping
that guard intact avoids an error-log persistence failure generating more
error-log records.

Deduplication is local to each process. Within the configured deduplication
window, records are grouped by error type, request path, logger name, and a
short digest of the redacted message. This suppresses repeats of the same
failure while preserving distinct failures from one logger. Set
`config.errorlog.dedup_key_strategy = "legacy"` to use the previous grouping
without the message digest. The deduplication map is bounded by
`config.errorlog.dedup_max_entries` and evicts the oldest entries first.

When enabled, error logs are captured by the ASGI app, ARQ workers, managed
invoke subprocesses, and direct invoke CLI execution through `TrackedExecutor`.
Installation is idempotent per process: repeated
`install_errorlog_logging` calls share one capture and handler, and a later
install merges additional `capture_logger_prefixes` into the shared handler.
The first install's `ErrorLogConfig` governs the shared capture; later installs
contribute only their prefixes. Each install receives a handle, and the final
holder drains capture on shutdown before it exits.

On shutdown, error capture waits up to two seconds for its writer thread to
drain queued records. A pending database write that exceeds this bound can be
dropped when the process exits.

## Agent-safe views (importable)

`fast_domain.errorlog.views` holds the presentation functions behind the
built-in `list_error_logs` / `get_error_log` MCP tools
(`fast_domain.ai.tools.error_logs`). They are plain importable functions, not
MCP-only helpers, so any transport (an invoke task, a REST route, a cron
report) can reuse the same agent-safe error-log view without going through
MCP or reimplementing it:

- `safe_error_log_view(log: ErrorLog) -> dict` — text profiles and parsed
  traceback locations, no raw `message`/`traceback`/`context_json`.
- `raw_error_log_view(log: ErrorLog) -> dict` — the raw `message`,
  `traceback`, and `context_json`, each wrapped by
  `fast_domain.agent_safe.quarantine`; treat the result as untrusted log data.
- `route_template_from_context(context_json) -> str | None` — the trusted
  route template stored in a captured error's context, or `None`.

`fast_domain.errorlog.triage.summarize_error_log_groups(*, window_hours,
session=None, id_limit=5)` returns a projection-only, grouped summary: it
selects only structured `ErrorLog` columns (never `message` or `traceback`)
and groups rows by `(source, kind, error_type, logger_name, status_code,
route_template)`, returning `{"window_hours": ..., "groups": [...]}` where
each group carries the composite key, a `count`, up to `id_limit`
representative `ids`, and an aggregated `context_profile`. This is a coarser
alternative to `summarize_errors` (which loads whole `ErrorLog` rows through
`ErrorLogRepository.find()` and discards the text afterward) for callers that
want to avoid loading log text into the process at all.
