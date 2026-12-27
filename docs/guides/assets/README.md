# Assets Guide

`fast_domain.assets` is the generic asset feature extracted from `mine-py` and maintained in `fast-domain`.

This guide is the entry point for the current implementation.

## What This Feature Owns

- Generic asset models and typed detail models
- Generic admin-only `/assets` API
- Asset create, read, update, soft delete, restore, purge, and tag services
- Canonical identity rules for duplicate prevention
- Generic helper functions for consumer project asset link rows
- Asset visibility policy for media delivery
- Asset-aware media delivery endpoint
- Optional project-side cleanup hooks for delete and purge
- Optional YouTube media download task and lifecycle; `yt-dlp` execution itself
  lives in `fast_domain.ytdlp` (see [yt-dlp Execution Layer](../ytdlp/README.md))
- Egress policy for server-side asset fetches: direct by default, optionally
  through a forward proxy via `config.egress.profiles["assets"]`. Ambient
  `HTTP_PROXY` / `HTTPS_PROXY` do not apply to guarded fetches. See
  [configuration.md](configuration.md#outbound-proxy)

## What This Feature Does Not Own

- Project-specific relation semantics
- Project-specific asset role meanings
- Project-specific child-record synchronization
- Project-specific cleanup implementations
- Project-specific presentation policy beyond the generic visibility levels

## Consumer Project Helpers

Consumer projects can use small public helpers for asset link integration without
moving project-specific relation semantics into fast-domain.

Asset observability helpers:

- Module: `fast_domain.assets.observability`
- Use for URL normalization, live `source_url` collection from project-owned
  asset link rows, and simple `empty` / `ready` / `missing` thumbnail status
  calculation.
- Keep project-specific role resolution, source URL extraction, and child
  relation traversal in the consumer project.

Multipart upload helper:

- Module: `fast_domain.assets.upload_helpers`
- `parse_meta_field(meta)` parses multipart `meta` form values as JSON object
  strings and raises HTTP 400 for invalid JSON or non-object payloads.
- The generic `/assets/audios`, `/assets/videos`, and `/assets/images`
  endpoints use the same helper.

## Current Asset Types

- `audio`
- `video`
- `image`
- `youtube`
- `link`

Create endpoints exist for all five types.

## Uploaded Media Validation

`POST /assets/images` accepts the extensions in
`config.assets.image_allowed_extensions` (by default `.jpg`, `.jpeg`, `.png`,
`.gif`, `.webp`, and `.avif`). The staged file is always validated as an image,
even when width and height are supplied: its format must be listed in
`config.assets.image_allowed_formats`, and its pixel count must not exceed
`config.assets.image_max_pixels`.

`POST /assets/audios` accepts the extensions in
`config.assets.audio_allowed_extensions` (by default `.mp3`, `.wav`, and
`.ogg`) and checks that the staged content has a recognized audio signature.
The general file extension and MIME allowlists do not make a document a valid
image or audio asset. Media responses include `X-Content-Type-Options: nosniff`.

## API Split

The feature now has two API surfaces.

### Admin API

Base path:

```text
/assets
```

This API is admin-only.

Expected behavior:

- unauthenticated: `401`
- authenticated non-admin user: `403`
- authenticated admin: `200` on success; the create endpoints also return `200`,
  not `201`

Use this API for CRUD, tagging, and operational management.

Thumbnails and screenshots can also be uploaded by hand:
`PUT` / `DELETE /assets/youtubes/{id}/thumbnail` and
`PUT` / `DELETE /assets/links/{id}/screenshot`. An upload enforces the
`thumbnail_*` / `screenshot_*` format and size settings and sets the sync status
to `manual`; a delete resets it to `none`. See
[API And Lifecycle](./api_and_lifecycle.md).

### Media Delivery API

Base path:

```text
/media
```

Current canonical endpoint:

- `GET /media/assets/{id}`

This endpoint is asset-aware and checks `AssetItem.visibility` before serving file-backed media. Media routes resolve optional callers through `get_optional_user_any_mount`, so this shared surface accepts valid tokens and cookies from every configured auth mount.

Supported visibility values:

- `public`
- `authenticated`
- `admin`

Current behavior:

- `public`
  - no login required
- `authenticated`
  - active logged-in user required
- `admin`
  - active admin user required

The media endpoint is intended for browser `<img>`, `<audio>`, and `<video>` usage with cookie auth.

## Response Contract

File-backed asset responses no longer expose `storage_path`.

Current public response fields relevant to delivery:

- `content_url`
- `visibility`

Response rules:

- `audio` / `video` / `image`
  - `content_url` is `/media/assets/{id}` when the asset is active and file-backed
- `youtube` / `link`
  - `content_url` is `null`
  - YouTube download files, when enabled and synced, use dedicated download URLs

`storage_path` remains an internal server-side field used for storage resolution and purge logic.

## File Delivery Rule

`GET /files/{path}` has been removed.

The only generic file delivery path for assets is now `GET /media/assets/{id}`.

`POST /files/upload` remains as the admin-only general file upload endpoint for non-asset uploads.

## Cookie-Based Media Delivery

The intended browser flow is:

1. user logs in through `/auth/login`
2. auth backend sets the cookie
3. client reads asset metadata from `/assets/*`
4. client uses `content_url` in media tags
5. browser sends the auth cookie automatically on `/media/assets/{id}`

This avoids the old problem where Bearer-authenticated API access succeeded but browser media requests failed.

## Design Rules

1. `DELETE /assets/items/{id}` is always a soft delete.
2. Restore only clears the generic asset soft-delete state.
3. Purge is the physical delete operation.
4. Purge removes the DB row and owned file for file-backed assets.
5. Generic asset updates only allow common editable fields.
6. Media access policy is controlled by `visibility`.
7. Client-side media rendering should use `content_url`, not storage paths.

### Repository Read Ordering

Asset repository reads preserve pending changes. Before executing a
`populate_existing` read, the repository flushes its session when it has new,
dirty, or deleted entries. A pending change therefore survives a repository
re-read and is persisted by the following `commit()`.

The asset repositories apply `populate_existing=True` in `_base_select()`. That
is not optional. Every relationship declared on `AssetItemModel` is
`lazy="noload"` (the `asset_item` back-references on the link and YouTube detail
models use `lazy="selectin"`), so a read without eager-load `options` leaves the
relationship populated as `None` rather than unloaded. Re-reading the same row
with `detail_load_options()` would then be a no-op without `populate_existing`,
and the eager load would silently return nothing. This is why the flag was
introduced alongside the explicit load options.

repom sessions default to `autoflush=False`, so the repository must explicitly
flush before its `populate_existing` query. Without that flush, the query would
overwrite the in-memory object from the database and discard the pending change.

This protection applies only to reads through the asset repositories. A raw
`session.execute(select(...).execution_options(populate_existing=True))` outside
those repositories can still discard unflushed changes; flush the session first.

`autoflush` is configurable through `CONFIG_HOOK` as `RepomConfig.autoflush`
since repom#100, and setting it to `True` removes the hazard. fast-domain leaves
it at the `False` default, because each consuming application configures repom
itself: a fast-domain-only override would make this test suite validate flush
semantics that consumers such as mine-py do not run. Applications that want
SQLAlchemy's default can opt in from their own config hook.

The current behavior is covered by
`test_asset_item_repository_preserves_pending_mutation_before_read` and
`test_sync_asset_item_repository_preserves_pending_mutation_before_read` in
[the repository tests](../../../tests/integration_tests/assets/test_asset_item_repository.py).

## Asset Source Field

`AssetItemModel.source` records where an asset was registered from.

### Value Convention

| Registration path | `source` value |
|-------------------|---------------|
| Admin API / admin UI (via fast-domain) | `"admin"` (set automatically) |
| Consumer project domain services | e.g. `"ani_dani"`, `"voicescript"` (set by caller) |
| Consumer project CLI / Invoke tasks | domain name fixed by each implementation |
| Existing rows after migration | `"legacy"` |

### fast-domain Default Behavior

The admin API endpoints (`POST /assets/audios`, `/videos`, `/images`, `/youtubes`, `/links`)
automatically set `source="admin"`. Consumer projects do not need to handle this.

### Consumer Project Responsibility

When calling `SyncAssetIngestionService` from a domain service or task,
**always pass the domain name as `source`**:

```python
service.create_or_link_image_from_url(
    url=url,
    group="ani_dani",
    source="ani_dani",   # required — identify the registering domain
)

service.create_or_link_image_from_bytes(
    content=content,
    filename=filename,
    source="voicescript",   # required
)
```

Every create-or-link call requires a nonblank `source`, even when an asset with
the same identity already exists. Source normalization runs before the identity
lookup, so omitting `source` or passing blank whitespace is rejected in either
case.

### Creation Helper Selection

| Use case | Helper |
|-----------|--------|
| Route multipart upload | `POST /assets/audios`, `/assets/videos`, or `/assets/images` |
| Synchronous image ingestion | `SyncAssetIngestionService.create_or_link_image_from_bytes` or `create_or_link_image_from_url` |
| Synchronous YouTube metadata batch | `AssetCreateService.get_or_create_youtube_assets` |
| Synchronous audio bytes | `AssetCreateService.create_audio_asset_from_bytes` |

The synchronous YouTube helpers require already-fetched metadata, and the
batch helper accepts an iterable of mappings with the same keyword fields as
`get_or_create_youtube_asset_sync`. The synchronous helpers flush rows but do
not commit; callers own the transaction. The audio helper accepts an optional
synchronous dispatcher callback for verification enqueueing.

### create-or-link Behavior

When an asset with the same identity already exists, the existing record is returned as-is.
`source` is **not overwritten** — the first registrant's value is preserved.

### Filtering

Assets can be filtered by repeated `source` values via the list API. Multiple
values use OR semantics, mirroring `tags`:

```
GET /assets/items?source=ani_dani
GET /assets/items?source=ani_dani&source=ani_lucky
```

Assets can be excluded by repeated `exclude_source` values. This combines with
all other filters, including `source`, and exclusion wins: an origin present in
both `source` and `exclude_source` is excluded:

```
GET /assets/items?exclude_source=markdown_editor&exclude_source=legacy
```

The `AssetItemFilterParams.source` field is also available for repository-level filtering
in consumer project services. Its type is `Optional[list[str]]`, matching `tags`; a bare
string (`source="admin"`) now raises a pydantic `ValidationError` instead of being coerced
into a single-value filter, so pass `source=["admin"]`.

Active source values can be discovered through the admin API:

```
GET /assets/sources
```

This endpoint returns source values that currently exist on active asset rows,
with per-source counts. It does not define project-specific display labels or
future source candidates with zero rows.

## Asset License Metadata

`AssetItemModel` carries generic rights bookkeeping fields, shared by every
asset type:

- `license_status`: review lifecycle enum `unknown | needs_review | approved |
  restricted | rejected`, default `unknown`, indexed.
- `license_url`: license or usage-terms documentation URL, default `""`.
- `license_note`: free-form license note, default `""`.
- `attribution`: required attribution text, default `""`.

These fields mirror `verification_status`: a generic review workflow, not a
project-specific role meaning, so they fit inside the assets feature boundary
even though "project-specific asset role meanings" are out of scope. A
project-specific production-funnel vocabulary (candidate/in_use/used/archived)
is deliberately not part of this feature and stays project-side.

`PATCH` / `PUT /assets/items/{id}` accept all four fields alongside the
existing common editable fields. `GET /assets/items` accepts `license_status`
as an exact-match filter.

## Tag Filtering

`GET /assets/items` accepts repeated `tags` query parameters:

```http
GET /assets/items?tags=bgm&tags=sample
```

Multiple tag values use OR semantics. The example above returns assets that have
either the `bgm` tag or the `sample` tag. Tag filtering is combined with existing
`q`, `type`, `source`, `deleted_only`, ordering, and pagination behavior; the
tag filter is applied before `offset` and `limit`.

Tag names are normalized with the asset tag name rule before filtering:
leading/trailing whitespace is trimmed, names are case-folded, and blank values
are ignored for query filters. Nonblank values use the same validation as tag
mutation payloads: after trimming and case-folding, names over 255 characters
or with remaining control characters return 422. Multiple tag values use OR
semantics. Assets are de-duplicated by asset id before pagination, and `total`
is the de-duplicated count before `offset` and `limit`.

The `q` filter searches title and note substrings, accepts at most 256
characters, and treats `%` and `_` literally. Longer values return 422.

Bulk tag removal is available for dashboard-style multi-select operations:

```http
POST /assets/tags/bulk-remove
```

The request accepts `pairs` of `asset_item_id` and `tag_ids`. Duplicate `tag_ids`
inside one pair are ignored. The endpoint allows partial success: successful
asset updates are returned in `updated_items`, while missing assets, missing
tags, or missing associations are reported in `failed_pairs`.

Bulk removal accepts at most 100 pairs per request. Split larger dashboard
selections into multiple requests.

## Per-Asset Job History

`asset_item_job_logs` (`AssetItemJobLogModel`) is a per-asset audit log for the
unstable background jobs that act on one asset at a time: YouTube downloads,
YouTube thumbnail syncs, link screenshot syncs, and link site checks. It
records terminal outcomes only — `succeeded`, `failed`, or `cancelled` — one
row per attempt, written once the attempt finishes. Queued
and processing transitions still live on the existing per-kind asset columns
(`download_status`, `thumbnail_sync_status`, etc.); this table does not
duplicate that in-flight state.

This generalizes the pattern `asset_item_verification_logs` already
established for `assets.verify`: a domain-owned outcome log that coexists
with TaskLog rather than replacing it.

### Why this is not TaskLog

TaskLog (`invoke`) records that a task *ran* — one row per invocation,
including batched cron runs that sweep many assets under a single row, and it
is purged after `tasks.task_log_retention_days` (default 30 days). It cannot
answer "what happened to asset N" per attempt, and it is not the right place
for a history meant to support future per-asset features (such as download
completion notifications). `asset_item_job_logs` answers a different
question: what happened to this asset. `task_log_id` on a job log row is a
best-effort deep link back to the TaskLog row that produced the attempt, not
a foreign key — TaskLog rows are purged, so the link is nullable and
unenforced.

The job log never stores stdout, traceback, or `TaskLog.message`. Those stay
in TaskLog, reachable through `task_log_id` -> `GET /tasks/logs/{log_id}`
(admin-only). The job log's `detail` JSON column stores only what happened to
the asset: kind-specific fields such as `download_mode`, download sizes, or
`http_status`, plus a sanitized error string and the retry count at the time
of the attempt.

### Live State vs Completed Attempts

Three stores describe one download, and each answers a different question:

| Store | Question | Lifetime |
| --- | --- | --- |
| asset row (`download_status`, `download_progress_*`, `download_error`) | what is the attempt doing right now | latest-only, overwritten by the next attempt |
| `asset_item_job_logs` | what happened on each finished attempt | append-only, kept through soft delete and removed only when the asset is purged (`ondelete=CASCADE`) |
| `task_logs` (invoke) | what did the task run print | purged after `tasks.task_log_retention_days` |

Clients poll the asset row for the in-flight attempt; `GET /assets/items?ids=`
already returns the download lifecycle and progress fields (`download_status`,
`download_progress_*`, `download_error`, the requested / started / finished
timestamps, and the download content URLs). It does not serialize the
`download_size_bytes`, `download_audio_size_bytes`, and
`download_video_size_bytes` columns, the retry bookkeeping
(`download_attempted_at`, `download_retry_count`, `download_disabled_at`,
`download_disabled_reason`), or the storage paths. The job log is not
a progress feed and is never written mid-attempt, so polling it to watch a
running download returns nothing until that attempt ends.

The two are joined by a commit-ordering guarantee: a background attempt writes
its job log row **in the same transaction** as the asset-state change that ends
it. `record_asset_job_outcome` only adds the row; the caller's existing
`commit_and_return` or `rollback_mark_failure_and_return` commits both together.
So when a poll observes `download_status` leaving `processing`, the matching
`asset_item_job_logs` row is already committed and visible to the next
`GET /assets/job-logs` request. A client can treat the settle it already polls
for as the signal to refresh the history: no second poll loop, and no window
where the two disagree.

Which store is authoritative depends on the question, not on which one is
fresher. The terminal fields on the asset row (`download_status` of
`downloaded` or `failed`, `download_finished_at`, `download_error`, the stored
sizes and storage paths) are the current-state copy: they describe the asset as
it stands now, and they are what the candidate queries, the atomic claim, and
list rendering read. The job log is the record of attempts. For the most recent
attempt the two agree by construction, because they are written in the same
transaction. For any earlier attempt only the job log has it, because the asset
row was overwritten. So a client asking "is this asset downloaded, and where is
the file" reads the asset row, and a client asking "what happened, and when"
reads the job log. Neither is a fallback for the other. The API exposes the
storage paths only as content URLs and does not serialize the stored sizes.

Only YouTube download has an in-flight state to poll. `YoutubeDownloadStatus`
carries `queued` and `processing` alongside the progress columns, because a
download is the one per-asset job a client can request individually and that
then runs for minutes under a worker. `ThumbnailSyncStatus` and
`ScreenshotSyncStatus` are `none` / `synced` / `failed` / `manual`, and
`SiteCheckStatus` is `unknown` / `ok` / `redirect` / `error` / `timeout`: those
three kinds run synchronously inside their batch task and never publish a
running state at all. The per-kind shape of live state therefore is not an
inconsistency to unify; three of the four kinds have no live state to unify.
What those kinds do share is the retry bookkeeping in `retry_policy.py`
(`attempted_at`, `retry_count`, `disabled_at`), which is candidate selection,
not progress.

Two cases end a request without producing a job log row, both deliberate:

- **Skips are not attempts.** `skipped_manual`, `skipped_disabled`,
  `skipped_not_requested`, `skipped_processing`, and `not_found` return
  without the caller touching the asset's download state, and write nothing.
  A skip is not an attempt, so there is no `skipped` job log status: the
  advertised values are `succeeded`, `failed`, and `cancelled` only.
- **Enqueue failures never reach a worker.**
  `POST /assets/youtubes/{item_id}/download-request` marks the asset `failed`
  and returns `503` when the ARQ enqueue itself fails. No attempt ran, so no
  row is written, and the caller already has the failure in the HTTP response.
  This is the one path where the asset row is `failed` with no matching job
  log row.

Folding the two together, by inserting the job log row at claim time, updating
it at the terminal state, and letting clients poll that row instead of the
asset, was considered and deferred. The asset row's atomic claim
(`UPDATE ... WHERE download_status IN (...)`) is the concurrency control and
cannot move, so every transition would have to write both places, and a row
left `processing` by a killed worker would need its own stale-lease
reconciliation. The time to revisit it is when download completion
notifications are built, since those want a durable per-attempt id to fire
from.

### Writer

`fast_domain.assets.services.asset_job_log_service.record_asset_job_outcome()`
is a small, session-only helper: it adds the row without committing, so
callers write it inside the same transaction as the asset-state change it
describes. It is called from the success/failure branches of
`YoutubeDownloadService`, `YoutubeThumbnailSyncService`,
`LinkScreenshotSyncService`, and `LinkSiteCheckService`, and from the queued
download cancel path in `youtube_download_orchestrator.py`.

`source` records what triggered the attempt: `api` for an explicit
asset-id-scoped request (a manual `POST /tasks/{task}/run` with `asset_ids`,
or the download-request flow), `cron` for a mode-driven sweep, `manual` as
the default for direct service calls (matching
`asset_item_verification_logs.source`).

### Read API

```
GET /assets/job-logs
```

Admin-only, filtered by `asset_item_id`, `kind`, `status`, `source`, and a
`created_at_from` / `created_at_to` range; ordered newest first (`id desc`)
by default. The same route serves both "attempts for one asset" (filter by
`asset_item_id`) and "recent activity across assets" (no filter, or filter by
`kind`), matching `GET /tasks/logs`'s pagination and `include_count`
behavior.

## Main Components

- Config: `src/fast_domain/assets/config.py`
- API: `src/fast_domain/assets/api/` (split by domain: `items.py`, `youtube.py`, `links.py`, `tags.py`, `media.py`, `job_logs.py`)
- Models: `src/fast_domain/assets/models/`
- Schemas: `src/fast_domain/assets/schemas/asset_item.py`
- Strategies: `src/fast_domain/assets/strategies/`
- Services: `src/fast_domain/assets/services/` (including `asset_image_subresource_service.py` for thumbnail/screenshot upload and delete transactions and for `ImageSubresourceSpec`, whose two instances `YOUTUBE_THUMBNAIL` and `LINK_SCREENSHOT` hold the values that differ between the two subresources and are used by the upload, delete and media routes, `asset_media_access.py` for media visibility policy, `ytdlp_runtime.py` for the adapter that builds `fast_domain.ytdlp` clients and the PO Token readiness gate from assets config, `thumbnail_fetch_client.py` for the YouTube thumbnail HTTP fetch, `asset_job_log_service.py` for the per-asset job history writer, and `asset_verification_dispatcher.py` for `AssetVerificationDispatcher`, which enqueues the `verify_asset_job` ARQ job after audio/video creation)
- Observability helpers: `src/fast_domain/assets/observability.py` (`is_valid_http_url`, `normalize_observed_urls`, `live_asset_source_urls`, `determine_thumbnail_status`, `refresh_thumbnail_observability`)
- Cleanup registry: `src/fast_domain/assets/cleanup.py`

Strategy modules import `fast_domain.assets.services.*` inside functions, not at module level. Importing the services package runs `services/__init__.py`, which imports `AssetCreateService`; that module imports the strategy classes and would otherwise create a circular import.

## YouTube Downloads

YouTube video downloads are opt-in. Set `config.assets.youtube_download_enabled=True`
and make `ffmpeg` and `ffprobe` available in the worker environment before running
download tasks.

### Runtime Dependencies

fast-domain declares the runtime tools it supports. Installing them is the
deployment side's responsibility; `scripts/setup_asset_e2e_tools.sh` is the
public installation mechanism that deployment automation can call without
reimplementing it.

| Tool | Supplied by | Installation owner | Supported minimum |
| --- | --- | --- | --- |
| `yt-dlp` and EJS solver | Project virtual environment via the `youtube` extra | fast-domain script runs `uv sync --inexact --extra youtube` | Lockfile version (`2026.10.26`) |
| `ffmpeg` | OS package | fast-domain script installs the OS package on apt-based Linux | 6.1.1 |
| `ffprobe` | OS `ffmpeg` package | fast-domain script installs the OS package on apt-based Linux | 6.1.1 |
| JavaScript runtime | Worker environment | Deployment owner installs Node.js | Node.js 22.0.0 |

An observed Windows 11 development host uses FFmpeg and FFprobe 8.1 from choco
`ffmpeg 8.1.0`. An observed Ubuntu 24.04.4 production host uses both tools at
6.1.1 from apt `ffmpeg 7:6.1.1-3ubuntu5`.
The declared 6.1.1 floor is the lower observed bound across those hosts, not a
tested minimum: versions below it have not been tested. See the [Runtime Info
Guide](../info/README.md) for readiness status meanings.

The setup script is idempotent and non-interactive when run as root or with
passwordless `sudo`. Its default installs `ffmpeg` and the `youtube` extra;
use `--tool ffmpeg`, `--tool ffprobe`, or `--tool yt-dlp` to select tools. Use
`--ffmpeg-package-version VERSION` to request an exact apt package version.
`--check` (also `--dry-run`) delegates readiness to
`asset-runtime-check info --json` and installs nothing. It exits `0` when the
selected tools meet requirements, `10` when one is missing or below its floor,
and `20` when the script itself cannot complete.

Windows setup remains manual: the shell script is for apt-based Linux. Install
an FFmpeg build and run `uv sync --inexact --extra youtube`, then
use the check-only command to verify the current shell. This is explicit so
Windows automation does not silently rely on an unsupported installer path.

Update `yt-dlp` by raising its dependency floor and refreshing the lockfile; do
not use `yt-dlp -U`, because pip-installed `yt-dlp` disables self-updates.

Current `yt-dlp` releases require both the matching EJS solver scripts and a
supported JavaScript runtime for YouTube extraction. The `youtube` and `all`
extras install `yt-dlp[default]`, which installs `yt-dlp-ejs` alongside the
selected yt-dlp release. fast-domain defaults to Node and passes
`--js-runtimes node` directly to every yt-dlp subprocess, including ARQ
workers. This does not rely on a user-global yt-dlp config file.

Install Node.js 22.0.0 or newer through the deployment's supported Node
distribution mechanism and make it available to the worker as `node`, or set
`config.assets.youtube_download_js_runtime` to `node:/absolute/path/to/node`.
`scripts/setup_asset_e2e_tools.sh --check --tool yt-dlp` verifies yt-dlp, Node,
and `yt-dlp-ejs` without installing anything; it exits `10` if any is missing
or below its supported version.

Without the configured runtime, yt-dlp reports:

```text
[youtube] No supported JavaScript runtime could be found. Only deno is enabled
by default
```

An upstream HTTP 400 / 403 status alone does not distinguish a stale `yt-dlp`
from a missing EJS solver or JavaScript runtime. First confirm the project
`yt-dlp` version matches the lockfile, then run the readiness check before
retrying. See yt-dlp's EJS wiki page for the options.

Check the resolved runtime tools with `asset-runtime-check`, the `/info`
endpoint, or the YouTube readiness gate run by `uv run e2e youtube`. These
checks report the resolved executable paths, raw version output, and normalized
versions when parsing succeeds. See the
[Runtime Info Guide](../info/README.md) for the machine-readable runtime tool
output contract. Use `asset-runtime-check info --json` for the YouTube download
tool readiness output without starting the application.

For local development, runtime E2E, or deployment automation, use the standard
setup entrypoint:

```bash
./scripts/setup_asset_e2e_tools.sh
```

If YouTube download E2E fails with upstream HTTP 400 / 403 errors, first
confirm that `uv run yt-dlp --version` matches the lockfile and that `[YouTube
Downloads]` in `uv run fast-domain-info` resolves `yt-dlp` from the project
environment.

Supported download modes:

- `normal`
- `audio_only`
- `video_only`
- `split_av`

Download tasks:

- `assets.youtube.download`
- `assets.youtube.download-failed`
- `assets.youtube.delete-downloads`

Clients can request a download through `POST /assets/youtubes/{id}/download-request`.
The endpoint enqueues `assets.youtube.download` for that asset through ARQ. It
marks the YouTube asset as `queued` only after the enqueue has succeeded; the
order of its steps and the enqueue-failure path are described in
[YouTube Download Lifecycle](./api_and_lifecycle.md#youtube-download-lifecycle).
Workers transition the asset to `processing`, then to `downloaded` or `failed`.

Admins can delete downloaded media without deleting the parent YouTube asset
through `DELETE /assets/youtubes/{id}/download`. This removes the stored
download file paths, clears the download lifecycle state, and sets
`download_requested=false` so the asset is not immediately picked up by the
normal download candidate query. The endpoint rejects `queued`, `processing`,
and `manual` download states. Operators can use `assets.youtube.delete-downloads`
with explicit `asset_ids` for the same operation from Invoke.

Runtime readiness for `yt-dlp`, Node, `yt-dlp-ejs`, `ffmpeg`, and `ffprobe` can be checked from
`uv run fast-domain-info` in the `[YouTube Downloads]` section.

### PO Token Provider

When YouTube returns HTTP 403 for GVS media requests despite a ready EJS runtime,
enable `youtube_download_po_token_provider_enabled` and run the matching bgutil
HTTP provider server. fast-domain pins the Python plugin and server contract to
version `1.3.2`; readiness fails when either version differs. The provider
supplies a per-video token, rather than static configured tokens, to whichever
YouTube client yt-dlp uses. fast-domain does not force a client; pin one only
through `youtube_download_player_client` (default unset).

Run the provider separately, for example with a deployment-managed container:

```bash
docker run --name bgutil-provider --restart unless-stopped --init \
  --network host --log-driver none brainicism/bgutil-ytdlp-pot-provider:1.3.2-node
```

On Docker Desktop for Windows, `--network host` does not reach the host loopback
address. Publish the port instead and point the base URL at it:

```bash
docker run --name bgutil-provider --restart unless-stopped --init \
  --log-driver none -p 4416:4416 brainicism/bgutil-ytdlp-pot-provider:1.3.2-node
```

Set `youtube_download_po_token_provider_base_url` to its local `/ping` endpoint
(default `http://127.0.0.1:4416`), without credentials in the URL (see
[Configuration](./configuration.md)). The health control request stays local, but the
provider must be able to reach the same configured assets forward proxy as yt-dlp.
For Docker, use host networking or an equivalent explicit route to the proxy; on
Docker Desktop for Windows, where host networking does not reach the host loopback
address as noted above, point the proxy host at `host.docker.internal` instead. A
required assets proxy fails closed; there is no direct-egress fallback. Do not put
proxy credentials or PO tokens in logs or configuration diagnostics. The provider
currently writes generated tokens to standard output, so `--log-driver none` keeps
Docker from persisting them. This also makes `docker logs` unavailable for the
container; use the `[YouTube Downloads]` section of `uv run fast-domain-info` to
verify provider plugin and server readiness.

Upgrade the Python plugin and provider container together. A deployment that
updates only one side from `1.3.1` reports `version_mismatch`; provider-mode
downloads then fail before yt-dlp runs until both sides use `1.3.2`.

The readiness gate runs once per asset download, immediately before any
yt-dlp invocation, rather than once per yt-dlp invocation; a `split_av`
download's audio and video stages therefore share a single probe. This check
is cached separately from the full `youtube_download_info` runtime probe
(yt-dlp/node/ffmpeg/ffprobe versions), so it stays cheap even when that
broader cache has expired mid-download.

Downloaded files are stored as files owned by the YouTube asset, not as separate
generic `audio` or `video` assets. API responses expose download URLs, not internal
storage paths. Media delivery follows the parent asset's `visibility`.

## Document Map

- [Usage](./usage.md)
- [Configuration](./configuration.md)
- [API And Lifecycle](./api_and_lifecycle.md)
- [Upload Field Resolution](./upload_field_resolution.md)
- [YouTube Thumbnail Client Guide](./youtube_thumbnail_client_guide.md)
- [Balanced Fetch Guide](./balanced_fetch_guide.md)
- [Auth Guide](../auth/README.md)
- [Files Guide](../files/README.md)
- [Testing Guide](../testing/README.md)
