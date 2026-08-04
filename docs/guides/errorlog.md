# Error Log Guide

Enable structured request and internal error capture with
`config.errorlog.enable = True`. Internal WARNING-and-higher records are
captured only when their logger name starts with one of
`config.errorlog.capture_logger_prefixes`.

The handler is attached to the configured logger namespaces; when an ancestor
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
window, records are grouped by error type, request path, and logger name. This
keeps same-type failures from different task loggers distinct, while each worker
process may still persist one matching record of its own.

On shutdown, error capture waits up to two seconds for its writer thread to
drain queued records. A pending database write that exceeds this bound can be
dropped when the process exits.
