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

Writer failures use the `fast_domain` logger and carry the
`fast_domain_errorlog=True` extra flag. The capture handler skips records with
this flag, preventing an error-log persistence failure from being captured
recursively. The default `fast_domain` prefix can therefore include this logger
safely.

Deduplication is local to each process. Within the configured deduplication
window, records are grouped by error type, request path, logger name, and a
short digest of the redacted message. This suppresses repeats of the same
failure while preserving distinct failures from one logger. Set
`config.errorlog.dedup_key_strategy = "legacy"` to use the previous grouping
without the message digest. The deduplication map is bounded by
`config.errorlog.dedup_max_entries` and evicts the oldest entries first.

Captured records pass deduplication first and then wait in an in-memory queue
for a background writer thread. Four `config.errorlog` fields set the sizes and
times of this path:

| Field | Default | Meaning |
| --- | --- | --- |
| `queue_size` | `1000` | Capacity of the queue between capture and the writer thread. A record that arrives while the queue is full is dropped, and the `fast_domain` logger writes the WARNING `ErrorLog queue is full; dropping event`. |
| `batch_size` | `50` | Largest number of queued records the writer inserts in one transaction. |
| `flush_interval_seconds` | `1.0` | How long the idle writer waits for a record before it checks again whether capture is stopping. It does not hold records back: the writer inserts a record as soon as it takes it from the queue, together with the records already waiting behind it. |
| `dedup_window_seconds` | `5.0` | Length of the deduplication window in seconds. A record is dropped when another record with the same deduplication key passed deduplication less than this many seconds earlier in the same process. `0` or a negative value turns deduplication off. |

With `config.errorlog.persist_synchronously` set (described below), records do
not enter the queue, so `queue_size`, `batch_size`, and `flush_interval_seconds`
do not apply to them; `dedup_window_seconds` still does.

When enabled, error logs are captured by the ASGI app, ARQ workers, managed
invoke subprocesses, and direct invoke CLI execution through `TrackedExecutor`.
Installation is idempotent per process: repeated
`install_errorlog_logging` calls share one capture and handler, and a later
install merges additional `capture_logger_prefixes` into the shared handler.
The first install's `ErrorLogConfig` governs the shared capture; later installs
contribute only their prefixes. Each install receives a handle, and the final
holder drains capture on shutdown before it exits.

Run `uv run invoke tasks.errorlog-selftest` to enqueue a marked WARNING through
the invoke worker bridge and check whether its `ErrorLog` row was persisted.
After enqueueing, the task waits up to 10 seconds by default
(`--timeout-seconds` accepts a value up to 60) and exits with status 1 when the
marker is missing. It requires an available invoke worker and the ErrorLog
table. Capture must be enabled and the `fast_domain` logger prefix included
for the self-test to pass.

ARQ's own job failure records use the `arq.worker` logger namespace. The
default `capture_logger_prefixes = ["fast_domain"]` does not capture those
records; add `"arq.worker"` when they should be stored.

On shutdown, error capture waits up to two seconds for its writer thread to
drain queued records. A pending database write that exceeds this bound can be
dropped when the process exits.

`config.errorlog.persist_synchronously` defaults to `False`, so captured
records are written by the background writer. Set it to `True` to persist each
record in the thread that emitted it; the logging call waits for that database
write to finish. Deduplication still runs first, and a failed write is logged
with the same fallback as the background writer instead of raising into the
caller. This is useful for consumer test suites that bind the database manager
to one in-memory SQLite connection shared across test and worker threads, where
concurrent use of that connection can fail.

The flag exists for `fast_domain.testing.synchronous_errorlog_capture` and test
configurations; do not set it in deployments. The ASGI middleware captures
request exceptions on the request path, so synchronous persistence runs a
database write on the event loop for every captured error. With
`config.errorlog.enable` set, `config.validate_http_security()` (called by
`create_app()`) raises `RuntimeError` when `config.exec_env` is a production
value, logs a warning in other environments, and stays silent under
`exec_env=test`, where the flag belongs. The built-in
`check_errorlog_persist_synchronously` security check reports `FAIL` in
production and `WARN` elsewhere whenever the flag is set, even while error-log
capture is disabled; see the [Security Check Guide](./security_check.md). ARQ
workers and invoke processes do not call `validate_http_security()`, so only
that security check covers them.

Error-log capture is installed once per process: the first
`install_errorlog_logging` call decides the settings, and later callers only add
logger prefixes. A test that needs synchronous persistence for an app created
with `config.errorlog.enable` therefore sets `persist_synchronously = True` in
the test configuration; `fast_domain.testing.synchronous_errorlog_capture`
(see the testing guide) covers tests that do not build the app first.

Captured `method` values are limited to 16 characters and `path` values to
2,048 characters, matching their database columns. Messages are limited by
`config.errorlog.max_message_chars` (default `8192`); tracebacks use the same
8,192-character default cap. Truncated values end with `...[truncated]`, which
is included in the configured maximum length. The writer first tries to insert
a batch, then retries its records individually if the batch fails so one bad
row does not discard other captured errors.

Error-log retention is disabled by default. Set
`config.errorlog.retention_days` to a positive number of days to enable the
daily `tasks.cleanup-error-logs` task (scheduled for 12:07). The task deletes
rows whose `created_at` is older than the configured cutoff; with retention
unset, it returns without deleting rows.

## Redaction

Captured messages and tracebacks use the shared text redaction helpers. By
default, they mask authorization values, private-key blocks, SQL and parameter
blocks, password hashes, email addresses, and values for sensitive key names
such as `password`, `token`, `secret`, and `api_key`. Credential-bearing URL
query and fragment parameters are also masked, including `key`, API keys,
access and refresh tokens, client secrets, and signatures. The parameter name
and surrounding URL parameters remain readable. An unterminated quoted value
for a sensitive key is masked from its opening quote to the end of the text.
Credentials in URL userinfo are also masked while the rest of the URL remains readable.

`config.errorlog.secret_key_pattern` controls the default key-name matching,
`config.errorlog.redact_patterns` adds regular-expression patterns, and
`config.errorlog.environment_secret_keys` lists environment variable names
whose values should be masked. The URL credential parameter rule is always
applied, including when `secret_key_pattern` is customized. Invoke and TaskLog
redaction reads these same `config.errorlog` settings even when error-log
capture is disabled.

Truncated task output trims each retention boundary with an 8,192-character
window, then extends the drop to a line break or delimiter when needed. It
redacts the retained head and tail separately before persistence. Bounded state
tracking follows sensitive quoted values, PEM blocks, and SQL or parameters
lines through the stream, so a tail that begins inside one of these constructs
stays masked through its closing quote, PEM end marker, or line break. An
incomplete construct with no close in the retained tail masks the entire tail.
An incomplete SQL or parameters block at the head boundary is masked through
the end of the retained head. Sensitive-key boundary tracking covers key
matches up to 256 characters and allows unbounded whitespace around the
assignment separator. Tracking uses constant-size state and a small bounded
carry, independent of the total task output size. This redaction is a safety net
for credentials emitted accidentally in natural formats; output producers can
evade pattern-based masking through formatting or encoding choices, so
adversarially constructed output is outside the guarantee.

Structured task results and text key-value pairs use the same key rule:
`secret_key_pattern` must match at the end of a key, case-insensitively. In text,
quoted key names and whitespace around the separator are supported. Values
under matching structured keys are replaced with `"[REDACTED]"` regardless of
their type, including in nested mappings and lists. Other result values retain
their types and recurse through the structure. Text redaction recognizes quoted
values in JSON and Python representations, including escaped quotes inside
values. With the default pattern, names such as `input_tokens`, `token_count`,
`tokens_used`, and `password_hint` remain readable because the sensitive word
does not occur at the end of the key.

## Authentication requirement

Enabling error log capture requires `config.auth.enable = True`. `create_app()`
calls `config.validate_http_security()`, which raises `RuntimeError`
("Authentication must be enabled for error-log tools ...") when
`config.errorlog.enable` is set and auth is disabled, in every environment. See
[Production Guide](./production.md) for the full list of sensitive features and
the auth baseline.

## Admin REST API

When `config.errorlog.enable = True`, the errorlog feature declaration
registers the router at `config.errorlog.router_path`
(`fast_domain.errorlog.api`). Both routes require the `admin` role:

| Route | Purpose |
|-------|---------|
| `GET /error_logs` | List error logs. Query: `source`, `kind`, `min_status_code`, `max_status_code` (100-599), `limit` (default 50, max 500), `offset`, `include_count` (default true) |
| `GET /error_logs/{log_id}` | Fetch one error log by id (`found: false` and `item: null` when absent) |

These routes return every column of the stored row (`to_dict()`), including
`message`, `traceback`, and `context_json` (redacted when captured). For an
agent-safe projection, use the views below or the built-in MCP tools instead.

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
