# Installation Extras

The base `fast-domain` install supports the default application factory without
auth, assets, queue, AI, screenshot, or database-driver feature stacks.

## How a consumer project installs fast-domain

The consumer projects do not install fast-domain from a package index. They add
this repository as a git submodule, name the checkout as a uv path source, and
list the extras they need in the requirement:

```toml
[project]
dependencies = [
    "fast-domain[auth,assets,postgres,postgres-async]",
]

[tool.uv.sources]
fast-domain = { path = "./submod/fast-domain", editable = true }
```

`uv sync` in the consumer project then installs fast-domain with those extras.
To add or remove a feature, change the extras in the requirement and run
`uv sync` again.

The consumer projects also list `repom` and `basekit` as their own
dependencies, with a `repom` path source that points at `submod/repom` inside
the fast-domain checkout and the same `basekit` git source as fast-domain's
`pyproject.toml`.

Contributors to this repository install every extra with
`uv sync --all-extras --dev`; see [AGENTS.md](../../AGENTS.md).

## Extras

Install only the features your application enables:

| Extra | Enables |
| --- | --- |
| `auth` | Authentication, `/info` and `/info/fds` runtime endpoints, and admin-protected file uploads. |
| `assets` | Asset ingestion, image validation, and link parsing. |
| `sqlite` | SQLite async database access. |
| `postgres` | PostgreSQL sync access through psycopg. |
| `postgres-async` | PostgreSQL async access through asyncpg. |
| `screenshots` | Playwright-backed link screenshots. |
| `arq` | Redis-backed job queues. |
| `ai` | MCP server support. |
| `youtube` | YouTube downloads with yt-dlp, its matching EJS solver, and the pinned `bgutil-ytdlp-pot-provider` PO Token provider plugin. |
| `all` | Every supported optional feature. |

Applications that enable auth, assets, tasks, or error logging also need a
database driver. Use `sqlite` for SQLite, or install both `postgres` and
`postgres-async` for PostgreSQL because the repository runtime uses sync and
async database access.

After installing `screenshots`, install the Chromium browser used by Playwright:

```bash
uv run playwright install chromium
```

## Missing extras

When an enabled feature is missing its extra, `create_app()` raises
`MissingOptionalDependencyError`. Its message ends with
`Install them with: pip install fast-domain[<extra>]`. That text is fixed in
`require_extra()` (`fast_domain.optional_dependencies`), and the messages for a
missing `arq` package, a missing `playwright` package, and RS* key validation
use the same `pip install fast-domain[...]` form. fast-domain does not know how
it was installed, so read the hint as the name of the missing extra: add that
extra to the `fast-domain[...]` requirement of the consumer project and run
`uv sync`.

The startup check for `youtube` (`require_extra("youtube")`) only verifies that
`yt_dlp` can be imported; it does not check the EJS solver or the PO Token
provider plugin.

## CI measurements

The Test workflow records clean-environment install time, package count, and
installed size in two jobs: `installation-smoke` (one run per extra, installed
with `uv sync --extra <extra> --no-dev --locked`) and
`minimal-installation-smoke` (the minimal install, `uv sync --no-dev --locked`).
Compare the minimal and `all` job summaries when reviewing dependency-boundary
changes.
