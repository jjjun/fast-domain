# Assets API And Lifecycle

This page describes the current API surface implemented in `src/fast_domain/assets/api/`.
The router is split by domain: `items.py`, `youtube.py`, `links.py`, `tags.py`,
`media.py`, and `job_logs.py`, with shared helpers in `common.py`.
`src/fast_domain/assets/api/__init__.py` exposes them as `ROUTERS`.

## API Surface

### Admin API

Base prefix:

```text
/assets
```

Asset item endpoints:

- `GET /assets/items`
- `GET /assets/items/{item_id}`
- `PUT /assets/items/{item_id}`
- `PATCH /assets/items/{item_id}`
- `DELETE /assets/items/{item_id}`
- `POST /assets/items/{item_id}/restore`
- `GET /assets/sources`

`GET /assets/items` accepts `include_count` (default `true`). When `false`, the
route skips the total count query for faster list retrieval and returns
`total: null`; `items` is unchanged. Pollers that only read per-item fields
(for example `download_progress_percent` via `?ids=`) should pass
`include_count=false`. This mirrors the same parameter on
`GET /assets/job-logs` and `GET /tasks/logs`.

Create endpoints:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`
- `POST /assets/youtubes`
- `POST /assets/links`

YouTube download settings:

- `PATCH /assets/youtubes/{item_id}/download`
- `POST /assets/youtubes/{item_id}/download-request`
- `DELETE /assets/youtubes/{item_id}/download`

Tag endpoints:

- `GET /assets/tags`
- `GET /assets/tags/{tag_id}`
- `POST /assets/tags`
- `PUT /assets/tags/{tag_id}`
- `PATCH /assets/tags/{tag_id}`
- `DELETE /assets/tags/{tag_id}`
- `POST /assets/tags/bulk-remove`
- `POST /assets/items/{item_id}/tags`
- `DELETE /assets/items/{item_id}/tags/{tag_id}`

Per-asset job history:

- `GET /assets/job-logs`

### Media API

Base prefix:

```text
/media
```

Current endpoints:

- `GET /media/assets/{item_id}`
- `GET /media/assets/{item_id}/thumbnail`
- `GET /media/assets/{item_id}/screenshot`
- `GET /media/assets/{item_id}/download`
- `GET /media/assets/{item_id}/download/audio`
- `GET /media/assets/{item_id}/download/video`

`GET /media/assets/{item_id}` serves `audio`, `video`, and `image` assets only.
The other endpoints serve files attached to `youtube` or `link` assets.
YouTube download endpoints infer the response media type from the stored file
extension and return inline file responses, so browser media tags can render
downloaded audio/video directly when the codec/container is supported.

## YouTube Download Lifecycle

`PATCH /assets/youtubes/{item_id}/download` only updates download settings.

`POST /assets/youtubes/{item_id}/download-request` is the worker-backed request
path. It requires `config.assets.youtube_download_enabled=True` and ARQ to be
enabled. The endpoint:

1. sets `download_requested=true`
2. optionally updates `download_mode`
3. stores `download_requested_at` while keeping `download_status="none"`
4. enqueues `assets.youtube.download` for the single asset with `force=false`
5. stores `download_task_log_id` and `download_arq_job_id`
6. sets `download_status="queued"` if the worker has not already advanced the
   asset state

The endpoint returns `409` when the asset is already `queued` / `processing`, or
when `download_status="manual"`. `manual` means operator-managed download state;
the client request API does not override it. Operators can still use the invoke
task directly with explicit `force=True` when they intentionally want to bypass
that skip behavior.

`download_arq_job_id` is nullable. If ARQ does not return a job id, API responses
return `null` rather than an empty string.

The endpoint does not persist `download_status="queued"` before ARQ enqueue
succeeds. If enqueue fails, the asset is marked `failed`, no TaskLog / ARQ job id
is stored on the asset, a sanitized failure message is stored in
`download_error`, and the endpoint returns `503`. If the API process stops after
`download_requested=true` is committed but before enqueue completes, the asset
remains `download_status="none"` and can be picked up by the normal download
task candidate query instead of becoming a stale queued request with no job id.

The worker sets `download_status="processing"` and `download_started_at` when
it begins the item. It then sets `download_status="downloaded"` with
`download_finished_at` on success, or `download_status="failed"` with
`download_error` and `download_finished_at` on failure.

New clients should use `download_finished_at` for lifecycle state.

On success or failure, the worker also writes one `asset_item_job_logs` row
(`kind="youtube_download"`) recording the outcome, the download mode, and
(on success) the stored file sizes; see [Per-Asset Job
History](./README.md#per-asset-job-history). Cancelling a queued download
through `PATCH /assets/youtubes/{item_id}/download` writes a
`status="cancelled"` row instead. `GET /assets/job-logs?asset_item_id=...`
answers "did I already download this one, and in which mode" without polling
the asset's single latest-download columns.

### Atomic Claim And Stale-Lease Retry

Transitioning a candidate row to `processing` is a single `UPDATE ... WHERE
id=:id AND download_status IN (...)` statement, checked against its affected
row count, not a read-then-write. This closes a race where two workers (or the
cron task and an admin-triggered `force=True` retry) both read a
not-yet-`processing` row, both pass the status check, and both start yt-dlp on
the same video. Only the caller whose `UPDATE` actually matches a row (rowcount
`1`) proceeds to download; every other concurrent caller sees rowcount `0` and
returns `skipped_processing` (or `skipped_manual` if the row is actually
`manual`) without touching yt-dlp.

`force=True` still bypasses `download_requested`, the failed-retry budget, and
`manual`, but it does not bypass a `processing` row that is still within its
lease: a `processing` row is only claimable under `force=True` once
`download_started_at` is older than
`youtube_download_timeout_seconds * 4`. The `4x` multiplier accounts for the
worst case of a single `_download_model` call: `split_av` mode runs two
sequential yt-dlp subprocesses (audio then video), and each one may retry once
with `youtube_download_fallback_format`, so a still-legitimate run can take up
to four subprocess timeouts before yt-dlp itself would give up. A forced retry
of a row that is not yet past that bound still returns `skipped_processing`.

`_query_download_candidates` (and the equivalent thumbnail candidate query)
order results deterministically: `download_requested_at` ascending with nulls
last, then `asset_item_id` ascending (thumbnail candidates, which have no
request timestamp, order by `asset_item_id` alone). This keeps a `LIMIT` on
the candidate query stable across calls so a consistently-failing subset of
rows cannot starve the rest of the queue.

### Download Progress

While a download is `processing`, the worker best-effort persists three
additional fields so clients can render a progress indicator:

- `download_progress_percent`: `0`-`100`, parsed from yt-dlp's own progress
  reporting.
- `download_progress_stage`: `audio` then `video` for `split_av` (the two
  sequential yt-dlp runs); `audio` for `audio_only`; `video` for
  `video_only`; `media` for `normal`.
- `download_progress_updated_at`: timestamp of the last recorded progress
  update.

Writes are throttled: at most one write every 5 seconds, and only once the
percent has moved by at least `1.0` since the last write, or the stage has
changed. A format-selector fallback retry (see
`youtube_download_fallback_format`) restarts the percent from the beginning
within the same stage. For `audio_only` and `split_av` downloads, the `-x`
audio-extraction post-processing step does not report progress, so the
percent can sit at `100` for a period before the run actually finishes.

Progress is best-effort: a failed progress write is logged and does not fail
the download, and a client must still key completion on
`download_finished_at` / `download_status`, never on
`download_progress_percent` reaching `100`.

Progress and history are separate contracts. The `download_*` fields on the
asset row describe the attempt running now; `asset_item_job_logs` describes
attempts that have finished. A client polling `GET /assets/items?ids=` can
refresh `GET /assets/job-logs?asset_item_id=...` once `download_status` leaves
`processing`: that attempt's job log row is committed in the same transaction
as the status change, so it is already visible. See [Live State vs Completed
Attempts](./README.md#live-state-vs-completed-attempts).

All three fields are reset to `null` whenever the other download bookkeeping
(`download_started_at`, `download_error`, etc.) is reset: at the start of a
new run, on success, on failure, and when downloaded media or a queued
request is cleared.

`PATCH /assets/youtubes/{item_id}/download` updates stored settings. When
`download_requested=false` is sent for a `queued` asset, the endpoint attempts to
abort the stored ARQ job id. If abort succeeds, or if the queued asset has no
stored ARQ job id, the asset is reset to `download_status="none"` and stored
TaskLog / ARQ ids are cleared. If ARQ abort fails, the endpoint returns `409`.
If the asset is already `processing`, the endpoint returns `409` because running
`yt-dlp` work is not force-cancelled through this settings endpoint.

`DELETE /assets/youtubes/{item_id}/download` deletes only the downloaded media
files owned by the YouTube asset. It does not delete the parent asset, YouTube
metadata, thumbnail file, tags, source, or visibility setting. After deletion,
the response has `download_content_url`, `download_audio_content_url`, and
`download_video_content_url` set to `null`.

The delete endpoint resets download state to a non-requested state:

- `download_requested=false`
- `download_status="none"`
- stored download paths cleared
- stored download sizes reset to `0`
- TaskLog / ARQ job ids cleared
- started / finished / downloaded timestamps cleared
- `download_error=""`
- progress percent / stage / updated-at cleared

`download_mode` is preserved. The endpoint returns `409` for `queued`,
`processing`, and `manual` states so queued/running/operator-managed work is not
silently removed. It also returns `409` when the underlying file cannot be
deleted after a short bounded retry because another process is still using it
or the server process lacks delete permission. In that case the DB download
state is not reset; close the media player/browser tab or release the file
lock, then retry.

## Create Flow

All create endpoints go through `AssetCreateService` and a type strategy.

High-level flow:

1. parse request payload
2. build canonical identity
3. check duplicate identity across active and soft-deleted rows
4. validate type-specific rules
5. for file-backed assets, upload the file under `upload_kind="asset"`
6. create `AssetItemModel`
7. create detail row
8. commit
9. serialize response
10. enqueue verification for audio and video when needed

### Service Create-Or-Get Flow

`AssetCreateService` also exposes sync-session helpers for consumer project
domain services:

- `get_or_create_youtube_asset(session, *, video_url=None, video_id=None, source, ...)`
- `get_or_create_link_asset(session, *, url, source, ...)`
- `get_or_create_uploaded_image_asset(session, *, file, upload_group, source, ...)`
- `get_or_create_uploaded_video_asset(session, *, file, upload_group, source, ...)`
- `fetch_youtube_metadata(*, video_url=None, video_id=None)` (no session; returns the fetched metadata dict)
- `fetch_link_metadata(*, url)` (no session; returns the fetched metadata dict, `{}` on fetch failure)

These helpers are not admin HTTP endpoints. They are intended for project-side
ingestion flows that need "reuse active asset, otherwise create" semantics.

Reuse behavior:

- active rows are matched by canonical identity
- uploaded image/video identity is `content_hash`
- YouTube identity is `video_id`
- link identity is `normalized_url`
- soft-deleted rows are not reused
- existing rows are returned without changing `source` or other asset fields

Create behavior:

- the helper creates the generic asset row and type detail row
- `verification_status` is `not_required`
- uploaded video uses `verification_status="pending"`
- the supplied sync session is flushed but not committed
- uploaded image/video helpers upload under `upload_kind="asset"`
- uploaded files are cleaned up if DB persistence fails after upload
- `source` is required for uploaded image/video helper calls
- YouTube metadata extraction must provide a valid `video_id`
- link metadata fetch failures fall back to empty metadata and still allow create

The YouTube and link helpers also accept `metadata=`: the fetched metadata
dict returned by the corresponding fetch helper, not the `meta` JSON supplied
through `meta_extra`. Passing it skips the network fetch. YouTube metadata
must include a valid `video_id` matching every supplied `video_id` or parsed
`video_url`; a missing `youtube_url` is filled with the canonical watch URL.
Link metadata may be `{}`, which preserves the normal link-title fallback.

For an ingestion flow that fetches many external assets, first build the
identity and look up existing assets in a read transaction. Close that
transaction, fetch metadata concurrently with no transaction open, then use a
short write transaction to call the create-or-get helper with `metadata=`.
The helper keeps its own existing-asset lookups to protect against a race
between the prefetch and write steps.

Role-specific titles can be composed with `AssetTitleService.resolve_role_title`
before calling these helpers. This keeps project role labels outside the generic
asset service while still producing stable asset titles:

```python
from fast_domain.assets.services.asset_title_service import AssetTitleService

title = AssetTitleService.resolve_role_title(
    provided_title=None,
    parent_title="Episode 12",
    role="thumbnail",
    asset_label="Image",
)
asset = await AssetCreateService().get_or_create_uploaded_image_asset(
    session,
    file=file,
    upload_group="episodes",
    source="my_project",
    title=title,
)
```

### Project-Owned Asset Link Helpers

Consumer projects own relation semantics such as parent model names, role
meanings, and child-record synchronization. `fast_domain.assets` provides only
generic helper functions for common link row operations:

- `fast_domain.assets.repositories.asset_link_helpers`
  - builds filters for parent id, `asset_item_id`, and `role`
  - finds one link by parent id and role
  - builds role maps or parent-id maps from link rows
  - bulk-deletes link rows by parent ids
- `fast_domain.assets.services.asset_link_lifecycle`
  - scores image asset links from image dimensions and source/preferred flags
  - marks a link as seen or missing
  - restores a soft-deleted link when the source appears again and the asset is active
- `fast_domain.assets.services.asset_ingestion_loops`
  - `sync_role_asset_links` runs a callback-based image ingestion loop for `(role, source_url)` pairs
  - `sync_child_thumbnail_asset_links` runs a callback-based child-record thumbnail ingestion loop

These helpers expect project-owned link models to provide the fields they use,
such as parent id, `asset_item_id`, `role`, `source_url`, lifecycle timestamps,
`is_current_source`, and `selection_score`. Role policy and child-record status
updates remain consumer project responsibilities.

### Link Model Contract

Project-owned link models used with the generic helpers should provide the
columns required by the helper they call.

Common repository helpers expect:

| Field | Required by |
|-------|-------------|
| project parent id column, e.g. `episode_id` | parent/role lookup and bulk delete helpers |
| `asset_item_id` or a configured asset FK | asset cleanup and asset lookup helpers |
| `role` | role lookup helpers and role ingestion loop |
| `source_url` | ingestion loops |

Lifecycle and ingestion helpers additionally expect these fields when they are
used by the project model:

| Field | Purpose |
|-------|---------|
| `asset_item` | active linked asset check and quality scoring |
| `first_seen_at` / `last_seen_at` / `last_missing_at` | source lifecycle tracking |
| `is_current_source` | whether the URL is still the current source |
| `selection_score` | generic image quality / preference score |
| `is_preferred` | optional score boost |
| `display_order` | optional stable display order |

Soft-delete contract:

- `deleted_at` is the preferred fast-domain convention for project-owned link rows.
- A model passed to helpers with `include_deleted=False` or registered in
  `AssetLinkRegistry` must define `deleted_at`.
  Missing both is treated as a model contract error instead of silently returning
  deleted rows.
- If both columns exist, read/filter helpers prefer `deleted_at`.

`AssetLinkRegistry` sets `deleted_at` to the current UTC time. Purge physically deletes rows by the configured asset foreign key. The
registry exposes single-asset and multiple-asset cleanup helpers:

- `soft_delete_for_asset(session, asset_id)`
- `soft_delete_for_assets(session, asset_ids)`
- `async_soft_delete_for_asset(session, asset_id)`
- `async_soft_delete_for_assets(session, asset_ids)`
- `purge_for_asset(session, asset_id)`
- `purge_for_assets(session, asset_ids)`

The multiple-asset helpers dispatch one statement per registered model with
`asset_fk IN (...)` and return the summed rowcount. Duplicate asset ids are
de-duplicated before dispatch, and an empty id list returns `0` without issuing
statements or flushing the session. The single-asset helpers delegate to the
multiple-asset helpers so their rowcount and flush behavior stay aligned.

The registry intentionally does not expose async purge yet. The current asset
purge task path uses a sync session; add an async purge helper only when an async
purge caller is introduced.

Ingestion loop error callbacks receive a short label that includes the caller's
role/record label and the URL host only. The full source URL is intentionally not
included in the callback label because callers often store the label in logs or
metrics. If a project needs the full URL for operator-only diagnostics, log it
under that project's own redaction policy.

## Visibility

`AssetItemModel.visibility` controls media delivery.

Current values:

- `public`
- `authenticated`
- `admin`

Default on create:

- `authenticated`

Current create contract:

- multipart create endpoints accept `visibility` as a form field
- JSON create endpoints accept `visibility` in the request body

Current update contract:

- `PATCH` / `PUT /assets/items/{id}` may update:
  - `title`
  - `note`
  - `visibility`
  - `license_status`
  - `license_url`
  - `license_note`
  - `attribution`

## Media Delivery Flow

`GET /media/assets/{id}` does the following:

1. load asset by id
2. reject missing or non-file-backed assets
3. evaluate `visibility`
4. resolve the internal `storage_path`
5. validate the resolved path stays under the upload root
6. return `FileResponse`

A `storage_path` that resolves outside the upload root (for example via `..`
segments) is rejected with `403 Access denied` rather than a raw resolution
error.

Current access behavior:

- `public`
  - no auth required
- `authenticated`
  - active logged-in user required
- `admin`
  - active admin required

This endpoint is designed for cookie-based browser requests.

## Response Shape

Asset responses now expose:

- `content_url`
- `visibility`

They no longer expose:

- `storage_path`

Rules:

- file-backed active assets return `content_url = "/media/assets/{id}"`
- non-file-backed assets return `content_url = null`
- YouTube assets may additionally return `thumbnail_content_url`,
  `download_content_url`, `download_audio_content_url`, and
  `download_video_content_url`

## Source Discovery

`GET /assets/sources` returns the distinct `AssetItemModel.source` values
currently present on active asset rows, with counts:

```json
{
  "items": [
    {"value": "admin", "count": 12},
    {"value": "ani_dani", "count": 240}
  ]
}
```

Use these values with `GET /assets/items?source=...` when building client-side
source filters. The endpoint intentionally reports runtime data only; consumer
projects remain responsible for source labels, grouping, and source candidates
that do not yet have rows.

## Item Filtering

`GET /assets/items` supports these asset-specific filters:

- `ids`: repeated asset item ids, matched by OR, at most 100 values
- `q`: title or note contains the value
- `type`: exact asset type
- `license_status`: exact license review status
- `visibility`: exact media delivery visibility
- `source`: repeated registration origin values, matched by OR
- `exclude_source`: repeated registration origin values to exclude
- `tags`: repeated tag names, matched by OR

Examples:

```http
GET /assets/items?tags=sample
GET /assets/items?tags=bgm&tags=sample
GET /assets/items?type=youtube&source=admin&tags=bgm&order_by=id:desc&offset=0&limit=50
```

`tags` values are normalized before filtering. The current normalization rule
trims leading/trailing whitespace and case-folds names, so matching is
case-insensitive. Multiple values return assets that have at least one of the
requested tags. Tag filtering is combined with other filters by AND and is
applied before `offset` and `limit`. Assets are de-duplicated by asset id before
pagination, and `total` is the de-duplicated count before `offset` and `limit`.
Blank tag query values are ignored after trimming.

`source` values use OR semantics the same way, but are not de-duplicated: `source`
matches a single column directly, with no join, so there are no duplicate rows to
collapse. `source` is combined with `exclude_source` by AND, and exclusion wins: an
origin present in both filters excludes the asset. Blank `source` query values are
ignored the same way blank tag values are.

`ids` values are de-duplicated before the 100-value limit is checked and before
querying; more than 100 unique values returns a 422. `ids` is combined with every
other filter by AND, so `ids` plus `type=youtube` narrows to the ids that are also
youtube assets. An id that does not exist (or that `deleted_only` excludes) is
silently absent from the response rather than causing an error, so one missing
asset does not fail a batch read.

## Tag Mutation Contract

Tag names used by create, update, and add-tags payloads follow the same
normalization and validation contract:

- leading and trailing whitespace is trimmed
- names are case-folded before storage and lookup
- empty names are rejected
- names longer than 255 characters are rejected
- control characters, tabs, and newlines are rejected

Bulk removal endpoint:

```http
POST /assets/tags/bulk-remove
```

Request:

```json
{
  "pairs": [
    {"asset_item_id": 1, "tag_ids": [10, 11]},
    {"asset_item_id": 2, "tag_ids": [10]}
  ]
}
```

Response:

```json
{
  "updated_items": [],
  "failed_pairs": []
}
```

The endpoint allows partial success. Duplicate `tag_ids` inside one pair are
ignored. Missing assets, missing tags, and tags that are not associated with the
target asset are reported in `failed_pairs`; successful asset updates are
returned in `updated_items`.

Tag filtering and bulk mutation are backed by these indexes:

- `asset_item_tag_links(asset_item_id, asset_item_tag_id)`
- `asset_item_tag_links(asset_item_tag_id, asset_item_id)`
- `lower(asset_item_tags.name)`

## Storage Layout

File-backed assets are stored under:

```text
<upload_root>/
  assets/
    <group>/
```

Examples:

- `uploads/assets/general/poster.png`
- `uploads/assets/anime/pv.mp4`

Internal DB `storage_path` examples:

- `assets/general/poster.png`
- `assets/anime/pv.mp4`

This internal path is no longer part of the API contract.

`YoutubeDownloadService` stages each `yt-dlp` download under
`<upload_root>/.tmp/` (created on demand) instead of the system temp
directory, so the final move into `<upload_root>/assets/youtube/` is a
same-filesystem rename rather than a cross-filesystem copy. `.tmp` is a
sibling of `assets/`, not nested under it, so it is not walked by asset
filesystem stats or purge, both of which only ever touch DB-known
`storage_path` values. Each download's temporary subdirectory is removed
after the attempt, whether it succeeds or fails.

A re-download whose container differs from the previously stored file (for
example `youtube_download_container` changing from `mp4` to `webm`, or a
fallback format selector) always creates a new file with the new suffix
instead of overwriting the old one in place; the old file is deleted once the
new `storage_path` is committed.

Likewise, `YoutubeThumbnailSyncService` re-syncing a thumbnail whose detected
image format differs from the previously stored file's extension (for example
JPEG to WebP) creates a new file with the new suffix instead of overwriting
the old one in place; the old file is deleted once the new
`thumbnail_storage_path` is committed.

## Removed Endpoint

The legacy direct file delivery endpoint has been removed:

- `GET /files/{path}`

Client code must use `content_url` and `GET /media/assets/{id}` instead.

## Delete / Restore / Purge

### Soft Delete

`DELETE /assets/items/{item_id}` marks the asset as deleted.

Effects:

- DB row remains
- duplicate identity stays reserved
- file is not removed yet
- media delivery returns no `content_url` for deleted assets

### Restore

`POST /assets/items/{item_id}/restore` clears the soft-delete state.

### Purge

Purge is handled by service and task code, not by an HTTP endpoint.

Effects:

- owned file is removed for file-backed assets
- owned YouTube thumbnail and downloaded media files are removed
- DB row is physically removed

YouTube downloaded media can also be removed without purging the parent asset:

- `DELETE /assets/youtubes/{item_id}/download`
- `assets.youtube.delete-downloads` with explicit `asset_ids`

## Examples

Image create:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "group=anime" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0" \
  -F "visibility=authenticated"
```

Browser usage:

```html
<img src="/media/assets/123" alt="cover">
```
