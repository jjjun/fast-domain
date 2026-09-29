# Invoke CLI Parameter Helpers

Reusable parsers for small Invoke task options are available from
`fast_domain.tasks.cli_helpers`.

## Helpers

- `parse_csv_values(raw)` parses comma-separated string options into trimmed
  non-empty values.
- `parse_csv_ints(raw)` parses comma-separated integer options and raises
  `ValueError` for invalid values.
- `ensure_at_most_one_option(**options)` raises `ValueError` when more than one
  of the given mutually exclusive options has a truthy value; pass each option
  as a keyword such as `ensure_at_most_one_option(ids=ids, all=all_items)`.
- `normalize_mode(mode, allowed_modes=..., label="mode")` normalizes
  dash/underscore and case differences before validating a mode option.

Use these for consumer project task modules when the option semantics are generic
CLI parsing. Keep domain-specific progress, repository lookup, and task behavior
inside the consumer project.
