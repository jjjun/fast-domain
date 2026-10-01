# Installation Extras

The base `fast-domain` install supports the default application factory without
auth, assets, queue, AI, screenshot, or database-driver feature stacks.

Install only the features your application enables:

| Extra | Install command | Enables |
| --- | --- | --- |
| `auth` | `pip install fast-domain[auth]` | Authentication, `/info` and `/info/fds` runtime endpoints, and admin-protected file uploads. |
| `assets` | `pip install fast-domain[assets]` | Asset ingestion, image validation, and link parsing. |
| `sqlite` | `pip install fast-domain[sqlite]` | SQLite async database access. |
| `postgres` | `pip install fast-domain[postgres]` | PostgreSQL sync access through psycopg. |
| `postgres-async` | `pip install fast-domain[postgres-async]` | PostgreSQL async access through asyncpg. |
| `screenshots` | `pip install fast-domain[screenshots]` | Playwright-backed link screenshots. |
| `arq` | `pip install fast-domain[arq]` | Redis-backed job queues. |
| `ai` | `pip install fast-domain[ai]` | MCP server support. |
| `youtube` | `pip install fast-domain[youtube]` | YouTube downloads with yt-dlp, its matching EJS solver, and the pinned `bgutil-ytdlp-pot-provider` PO Token provider plugin. |
| `all` | `pip install fast-domain[all]` | Every supported optional feature. |

Applications that enable auth, assets, tasks, or error logging also need a
database driver. Use `sqlite` for SQLite, or install both `postgres` and
`postgres-async` for PostgreSQL because the repository runtime uses sync and
async database access.

After installing `screenshots`, install the Chromium browser used by Playwright:

```bash
playwright install chromium
```

When an enabled feature is missing its extra, application startup raises an
error with the exact `pip install fast-domain[...]` command. The startup check
for `youtube` (`require_extra("youtube")`) only verifies that `yt_dlp` can be
imported; it does not check the EJS solver or the PO Token provider plugin.

The Test workflow records clean-environment install time, package count, and
installed size in two jobs: `installation-smoke` (one run per extra) and
`minimal-installation-smoke` (the minimal install). Compare the minimal and
`all` job summaries when reviewing dependency-boundary changes.
