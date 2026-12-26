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

The repeated `ids`, `source`, `exclude_source`, and `tags` filters accept at
most 100 unique values each. Each `source` and `exclude_source` value is limited
to 255 characters; tag values are limited to 255 characters before
normalization. Blank values are ignored. Tags are de-duplicated after
normalization, while the other string filters are de-duplicated as supplied.
Requests beyond these limits return `422`.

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

Manual thumbnail / screenshot upload:

- `PUT /assets/youtubes/{item_id}/thumbnail`
- `DELETE /assets/youtubes/{item_id}/thumbnail`
- `PUT /assets/links/{item_id}/screenshot`
- `DELETE /assets/links/{item_id}/screenshot`

`PUT` takes a multipart `file` and replaces the stored image. The upload is
validated against the asset config: `thumbnail_allowed_formats` /
`thumbnail_max_size_bytes` for YouTube thumbnails and
`screenshot_allowed_formats` / `screenshot_max_size_bytes` for link screenshots
(a violation returns `400`). On success `thumbnail_sync_status` /
`screenshot_sync_status` becomes `"manual"`, the synced-at timestamp is set, and
the previous file is removed. The stored filename uses the canonical extension
for the detected image format, so media responses use the matching `Content-Type`.
The sync tasks skip `manual` rows unless run with `force`. `DELETE` removes the
stored file, clears the stored path and synced-at timestamp, and resets the
status to `"none"`. Both return the serialized `item`; an id that is missing or
not a YouTube (or link) asset returns `404`.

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

`GET /assets/tags` accepts an optional `name` query parameter for substring
matching. `%` and `_` are treated literally; values longer than 256 characters
return `422`.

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

All media endpoints support conditional requests. File responses carry `ETag`
and `Last-Modified`. A matching `If-None-Match` (any listed ETag, ignoring a
`W/` prefix, or `*`) returns `304 Not Modified` with no body; only when
`If-None-Match` is absent does an `If-Modified-Since` at or after the file's
modification time do the same. The `304` repeats `Cache-Control`, `Vary`,
`ETag`, and `Last-Modified`.

`Vary: Origin, Cookie` is set on every file and `304` response. `Cache-Control`
is `public, max-age=3600` for `public` assets. Other visibilities use
`config.assets.authenticated_media_cache_control` (default `private, no-store`);
on the thumbnail, screenshot, and download endpoints a configured value without
`no-cache` / `no-store` is replaced by `private, no-cache`, so clients
revalidate those mutable files.

### Errors

Request fields backed by bounded database columns are length-validated before
service work. Asset titles and site names are limited to 255 characters,
`license_url` to 512, and link URLs to 2048 characters; a link URL whose
normalized identity key exceeds 512 characters is also rejected with `422`.

The assets API preserves messages for authored validation, not-found, duplicate,
and file-service errors. An unexpected `ServiceError` returns
`{"detail": "Internal asset service error"}`. The underlying exception is
logged for operators and is not included in the response. Asset
`verification_error` fields contain only the exception class name; they do not
include ffprobe stderr or storage paths.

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

The endpoint returns `409` when `youtube_download_enabled` is false, with the
detail `YouTube download is disabled`. It also returns `409` when the asset is
already `queued` / `processing`, or when `download_status="manual"`. `manual`
means operator-managed download state; the client request API does not override
it. Operators can still use the invoke task directly with explicit `force=True`
when they intentionally want to bypass that skip behavior.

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
worst case of a single `_download_model` call: `youtube_download_timeout_seconds`
applies to each yt-dlp subprocess, and `split_av` mode runs two sequential
subprocesses (audio then video). The audio stage may retry once with
`youtube_download_fallback_format`, so a still-legitimate run takes up to three
subprocess timeouts before yt-dlp itself would give up; the bound keeps one
timeout of headroom. A forced retry of a row that is not yet past that bound
still returns `skipped_processing`.

`_query_download_candidates` orders results deterministically:
`download_requested_at` ascending with nulls last, then `asset_item_id`
ascending. This keeps a `LIMIT` on the candidate query stable across calls so a
consistently-failing subset of rows cannot starve the rest of the queue. The
thumbnail candidate query has no request timestamp and is ordered by its
attempted-at timestamp instead; that order is described under
[Failed Task Retry Policy](./configuration.md#failed-task-retry-policy).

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
TaskLog / ARQ ids are cleared. If the abort call returns `False` (ARQ could not
abort the job), the endpoint returns `409`. If the abort call raises or does not
finish within 10 seconds, the endpoint returns `503`. In both cases the asset
stays `queued`.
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
- requested / started / finished timestamps cleared
- `download_error=""`
- progress percent / stage / updated-at cleared

`download_mode` is preserved. The endpoint returns `409` for `queued`,
`processing`, and `manual` states so queued/running/operator-managed work is not
silently removed. It also returns `409` when the underlying file cannot be
deleted after a short bounded retry because another process is still using it
or the server process lacks delete permission. In that case the DB download
state is not reset; close the media player/browser tab or release the file
lock, then retry.

### Project-Side Entry Points

The three endpoints above are thin wrappers over
`fast_domain.assets.services.youtube_download_orchestrator`. Project code that
wraps a YouTube asset should call these async functions instead of
reimplementing commit ordering, ARQ enqueue, and queued-job abort handling:

- `request_download(session, item_id, payload)` returns
  `YoutubeDownloadRequestResult` (`asset`, `task_log_id`, `arq_job_id`, `status`)
- `update_download_settings(session, item_id, payload)` returns
  `YoutubeDownloadSettingsUpdateResult` (`asset`)
- `delete_download(session, item_id)` returns `YoutubeDownloadRemovalResult`
  (`asset`, `file_deleted`)

`session` is an `AsyncSession`. `payload` is `AssetItemYoutubeDownloadRequest`
or `AssetItemYoutubeDownloadUpdate` from `fast_domain.assets.schemas.asset_item`.
The module does not import FastAPI. It raises `ResourceNotFoundError`,
`ConflictError`, and `ServiceUnavailableError`, which the assets router maps to
`404`, `409`, and `503`; a caller outside the router maps them itself.

## Create Flow

All create endpoints go through `AssetCreateService` and a type strategy.

High-level flow:

1. parse request payload
2. for file-backed assets, stage the uploaded file
3. build canonical identity, check duplicate identity across active and
   soft-deleted rows, and validate type-specific rules
4. for file-backed assets, store the staged file under `upload_kind="asset"`
   (for `video`, a stored file whose extension is not `.mp4` is rejected after
   this step, and the stored file is removed)
5. create `AssetItemModel`
6. create detail row
7. commit
8. enqueue verification for audio and video when ARQ is enabled
9. serialize response

The order inside step 3 depends on the asset type:

- `audio`, `video`, `image`: the type-specific rules are validated first (for
  `image` this includes validating the staged file as an image). The identity is
  then built from the content hash and checked for duplicates.
- `youtube`: metadata is resolved first, and the identity is built from the
  `video_id` it yields. The duplicate check follows, and the type-specific rules
  are validated last.
- `link`: the identity is built from the normalized URL and checked for
  duplicates before page metadata is fetched. The type-specific rules are
  validated last.

[End-to-End Flow](./upload_field_resolution.md#end-to-end-flow) lists the steps
of each type.

`SyncAssetIngestionService` image ingestion is not a create endpoint and has its
own order: it looks up the identity before it resolves dimensions or validates
the create payload, and it returns an existing active asset unchanged. See
[Image URL Ingestion](./upload_field_resolution.md#image-url-ingestion).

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
- soft-deleted rows are never reused; what happens instead depends on the helper:
  - `get_or_create_youtube_asset` / `get_or_create_link_asset` skip soft-deleted
    rows and create a second row with the same identity (identity has no unique
    constraint)
  - `get_or_create_uploaded_image_asset` / `get_or_create_uploaded_video_asset`
    raise `DuplicateResourceError` when the matching row is soft-deleted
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
`video_url`. Its `youtube_url` is always replaced with the canonical watch URL
built from that `video_id` (`https://www.youtube.com/watch?v=<video_id>`),
whether or not the dict already has one.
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
    role_label="thumbnail",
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

`resolve_role_title` takes keyword-only arguments. `role_label` may be `None`
or blank, in which case it is skipped. The optional `general_role_labels` is a
set of labels treated as generic and left out of the title (for example
`general_role_labels={"general"}`). A non-blank `provided_title` always wins.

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

`fast_domain.assets.services` re-exports the lifecycle helpers
(`mark_link_seen`, `mark_link_missing`, `score_asset_link`,
`asset_quality_score`, `has_active_asset`) and both ingestion loops.

Lifecycle helper semantics:

- `asset_quality_score(asset)` is `width * height / 100000` of `asset.image`
  (`0.0` without image dimensions). `score_asset_link` adds `1.0` when the link
  is the current source and `10000.0` when it is preferred.
- `mark_link_seen(link, *, asset, now, display_order=None)` restores a
  soft-deleted link, sets `first_seen_at` once, sets `last_seen_at`, clears
  `last_missing_at`, sets `is_current_source=True`, and recomputes
  `selection_score`.
- `mark_link_missing(link, *, now)` does not soft delete: it sets
  `is_current_source=False` and `last_missing_at`, and recomputes
  `selection_score` when the link has an asset. It also restores a soft-deleted
  link whose asset is still active. It returns `True` when the link was
  restored or was previously the current source.
- `has_active_asset(link)` is true when `link.asset_item` exists and is not
  soft-deleted.

Reactivation in the ingestion loops (`sync_role_asset_links`,
`sync_child_thumbnail_asset_links`): an existing link with the same source URL
(within the same role or record) that is not soft-deleted and still has an
active asset is only passed to `mark_link_seen`, with no re-ingest. A matching
link that is soft-deleted, or whose asset is missing or soft-deleted, is
re-ingested through the caller's `ingest_image` callback and then reactivated
in place: `asset_item_id` and `source_url` are updated and `mark_link_seen`
restores the row. Links whose source was not seen in the pass go through
`mark_link_missing`; the `soft_deleted` count in the returned dict is the number
of links it reported as changed (no `deleted_at` is set by that step). Both
loops flush the session when anything changed, including a link that only
became the current source again, so the change is visible to SQL before the
caller commits.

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
- A model registered in `AssetLinkRegistry` must define `deleted_at`;
  `register()` raises `AttributeError` otherwise.
- The `asset_link_helpers` map helpers called with `include_deleted=False`
  filter with `not_deleted_filter(model)`. It uses `deleted_at` when the model
  defines it and otherwise an `is_deleted` column. A model with neither raises
  `AttributeError` (a model contract error) instead of silently returning
  deleted rows.
- If both columns exist, `not_deleted_filter` prefers `deleted_at`. The
  row-level `is_deleted(row)` check used by the lifecycle helpers reads the
  row's `is_deleted` attribute when it has one, and `deleted_at` otherwise.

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

1. load asset by id; a missing or soft-deleted id returns `404`
2. evaluate `visibility`; a caller who fails it gets `401` / `403`
3. reject non-file-backed assets with `404`
4. resolve the internal `storage_path`
5. validate the resolved path stays under the upload root
6. return `FileResponse`

The subresource routes (`/thumbnail`, `/download`, `/download/audio`,
`/download/video`, `/screenshot`) use the same order: load the asset, evaluate
`visibility`, and only then check the asset type and the stored file. Visibility
is evaluated before any check that depends on the asset type, `storage_path` or
a subresource path, so a caller who may not read the asset gets the same `401` /
`403` whatever its type or stored files. The specific `404` details (`Asset
media not found`, `Thumbnail not found`, `Download not found`, `Screenshot not
found`) are returned only to callers who passed the visibility check. A missing
or soft-deleted id still returns `404` to every caller, so the existence of an
asset id is not hidden by this order.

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
- YouTube assets also return `thumbnail_sync_status` (`none`, `synced`,
  `failed`, or `manual`); `thumbnail_content_url` is `null` until a thumbnail
  file is stored
- link assets return `site_check_status` (`unknown`, `ok`, `redirect`, `error`,
  or `timeout`), `site_checked_at`, `site_check_http_status`,
  `screenshot_sync_status` (`none`, `synced`, `failed`, or `manual`), and
  `screenshot_content_url` (`"/media/assets/{id}/screenshot"`, or `null` until
  a screenshot file is stored)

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
- `q`: title or note contains the value (at most 256 characters; longer values
  return `422`; `%` and `_` are matched literally)
- `type`: exact asset type
- `license_status`: exact license review status
- `visibility`: exact media delivery visibility
- `source`: repeated registration origin values, matched by OR
- `exclude_source`: repeated registration origin values to exclude
- `tags`: repeated tag names, matched by OR; blank values are ignored, and
  nonblank values use tag mutation validation (after trimming and case-folding,
  names over 255 characters or with remaining control characters return `422`)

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

Manual YouTube thumbnail and link screenshot uploads also use a unique filename
for every upload, retaining the `yt_thumb_{video_id}` and
`link_screenshot_{item_id}` prefixes. The previous file is deleted only after
the replacement path is committed, and only when its path differs from the new
one. Purge checks whether any non-deleted asset still references each stored
path before deleting it. This protects active media that shares a legacy
deterministic path with a soft-deleted asset.

## Removed Endpoint

The legacy direct file delivery endpoint has been removed:

- `GET /files/{path}`

Client code must use `content_url` and `GET /media/assets/{id}` instead.

## Delete / Restore / Purge

### Soft Delete

`DELETE /assets/items/{item_id}` marks the asset as deleted. The route is backed
by `AsyncAssetDeleteService(session, relation_cleanup=None).soft_delete_asset(asset_id)`
(exported from `fast_domain.assets.services`), which returns `None` when the
asset does not exist or is already deleted. The optional `relation_cleanup`
callback runs before the commit; the route passes
`config.assets.soft_delete_relation_cleanup` when it is configured.

Effects:

- DB row remains
- duplicate identity stays reserved for the admin create endpoints and the
  uploaded image/video helpers (`DuplicateResourceError`); the YouTube and link
  create-or-get helpers do not honor the reservation and create a new row (see
  [Service Create-Or-Get Flow](#service-create-or-get-flow))
- updating an active asset checks identity conflicts against active assets only;
  another soft-deleted row with the same identity does not block the update
- restoring a soft-deleted asset returns `409` when an active asset already has
  the same identity
- YouTube downloads, YouTube thumbnail sync, link site checks, and link
  screenshot sync skip soft-deleted assets during retention, including explicit
  asset IDs; explicit IDs report `skipped_deleted`
- tag add/remove routes treat soft-deleted assets as not found, including
  `POST /assets/tags/bulk-remove`, whose `failed_pairs` reason is
  `asset_not_found`
- file is not removed yet
- media delivery returns no `content_url` for deleted assets

### Restore

`POST /assets/items/{item_id}/restore` clears the soft-delete state. The route
is backed by `AsyncAssetRestoreService(session).restore_asset(asset_id)`, which
returns an `AssetRestoreResult` whose `status` is `restored`, `not_found`, or
`skipped_not_deleted` (the route maps the last two to `404` and `400`).
When an active asset already has the same identity, restore returns `409` and
leaves the deleted asset unchanged.
`AssetRestoreService` is the sync counterpart used by the `assets.restore`
Invoke task.

### Purge

Purge is handled by service and task code (`AssetPurgeService` and the
`assets.purge` Invoke task), not by an HTTP endpoint.

Effects:

- owned file is removed for file-backed assets
- owned YouTube thumbnail and downloaded media files are removed
- any path still referenced by a non-deleted asset is preserved, including
  main storage paths, YouTube thumbnail/download paths, and link screenshots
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
