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
