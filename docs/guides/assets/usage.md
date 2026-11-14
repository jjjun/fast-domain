# Assets Usage

This page describes how consumer projects should use `fast_domain.assets` as it exists today.

## Enable The Feature

Example:

```python
def hook_config(config):
    config.assets.enable = True
    return config
```

## Use The Admin API For Management

The generic `/assets` API is admin-only.

Use it for:

- creating assets
- listing assets
- updating title, note, visibility, and the license fields (`license_status`,
  `license_url`, `license_note`, `attribution`)
- deleting and restoring assets
- managing tags

## Use `content_url` For Media Rendering

For file-backed assets, clients should render media from `content_url`.

Examples:

- image: `<img src={item.content_url}>`
- audio: `<audio src={item.content_url} controls>`
- video: `<video src={item.content_url} controls>`

Do not build URLs from `storage_path`.
`storage_path` is no longer part of the API response contract.

## Visibility Model

Each asset has a `visibility` value.

Current values:

- `public`
- `authenticated`
- `admin`

Default:

- `authenticated`

Suggested usage:

- public promotional images or videos
  - `public`
- logged-in user content
  - `authenticated`
- operational or backoffice-only media
  - `admin`

## Auth Model For Browsers

The recommended client model is cookie-based media delivery.

Expected flow:

1. login through `/auth/login`
2. backend sets auth cookie
3. admin UI reads asset metadata from `/assets/*`
4. UI renders `content_url`
5. browser requests `/media/assets/{id}` with the cookie

This works naturally with `<img>`, `<audio>`, and `<video>`.

## File-Backed Asset Create Parameters

Multipart endpoints:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`

Common fields:

- `file`
- `group`
- `title`
- `note`
- `meta`
- `visibility`

Type-specific fields still apply.

## JSON Asset Create Parameters

JSON endpoints:

- `POST /assets/youtubes`
- `POST /assets/links`

These also accept `visibility`, even though they are not served by `/media/assets/{id}`.

This keeps a consistent asset policy model across asset types.

## Service Create-Or-Get Helpers

Consumer project domain services that need to register the same external
YouTube or link asset repeatedly should use `AssetCreateService` with a sync
SQLAlchemy session:

```python
from fast_domain.assets.services import AssetCreateService

asset, metadata = await AssetCreateService().get_or_create_youtube_asset(
    session,
    video_url="https://youtu.be/dQw4w9WgXcQ",
    source="my_domain",
)

asset, metadata = await AssetCreateService().get_or_create_link_asset(
    session,
    url="https://example.com/news",
    source="my_domain",
)
```

For transaction-sensitive ingestion, `AssetCreateService` also provides
session-free fetch helpers:

```python
youtube_metadata = await AssetCreateService.fetch_youtube_metadata(
    video_url="https://youtu.be/dQw4w9WgXcQ",
)
link_metadata = await AssetCreateService.fetch_link_metadata(
    url="https://example.com/news",
)
```

Pass the fetched metadata dict through the `metadata=` keyword when calling
`get_or_create_youtube_asset()` or `get_or_create_link_asset()`. This is not
the `meta` JSON passed through `meta_extra`, and it skips the helper's network
fetch. YouTube metadata must contain a valid `video_id` that matches every
provided `video_id` and `video_url`; the helper fills a missing `youtube_url`
with the canonical watch URL. Link `metadata={}` is valid and retains the
usual title fallback.

The recommended batch pattern is: use
`AssetIdentityService.build_youtube_identity()` or `build_link_identity()` and
`find_existing_asset()` in a read transaction, close it, fetch the missing
metadata concurrently without a transaction, then open one short write
transaction and pass each result through `metadata=`. The create-or-get helper
performs its own identity lookups as well, so a concurrently created asset is
still returned unchanged.

These helpers first look up an active asset by canonical identity. If an active
row already exists, they return it as-is and do not overwrite
`AssetItemModel.source`, title, note, visibility, or detail fields. Soft-deleted
rows are ignored for reuse. When no active row exists, the helper creates a new
generic `AssetItemModel` plus the YouTube or link detail row and flushes the
provided session.

YouTube lookup uses the canonical `video_id` identity and accepts either
`video_url` or `video_id`. URL parsing is exposed as:

```python
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy

video_id = YoutubeStrategy.extract_video_id(url)
is_valid = YoutubeStrategy.is_valid_video_id(video_id)
```

Link lookup uses the normalized URL identity from
`AssetIdentityService.build_link_identity()`. Link metadata fetch failures are
treated as empty metadata so caller workflows can still create the link asset.
YouTube metadata extraction failure remains a validation error because the
`video_id` is required.

`POST /assets/youtubes` also accepts:

- `youtube_url`: accepts canonical watch URLs such as
  `https://www.youtube.com/watch?v=<video_id>`, short share URLs such as
  `https://youtu.be/<video_id>?si=...`, and embed URLs. Stored responses
  canonicalize this field to `https://www.youtube.com/watch?v=<video_id>`.
- `download_requested`
- `download_mode`: `normal`, `audio_only`, `video_only`, or `split_av`

Use `PATCH /assets/youtubes/{id}/download` to change those settings after create.

Use `POST /assets/youtubes/{id}/download-request` when a client wants to request
an immediate worker-backed download for one YouTube asset. The request body may
include `download_mode`; the server sets `download_requested=true`, enqueues
`assets.youtube.download` through ARQ, then marks the asset
`download_status="queued"` with `task_log_id` / `arq_job_id` for task polling.
If enqueue fails, the asset is marked `failed` and is never left in `queued`
without an ARQ job id.

Sending `download_requested=false` to `PATCH /assets/youtubes/{id}/download`
attempts to abort a queued ARQ job. Successful queued cancellation resets the
download state to `none`. Downloads already in `processing` are not cancelled by
the settings endpoint and return `409`.

YouTube download lifecycle fields in the asset response:

- `download_status`: `none`, `queued`, `processing`, `downloaded`, `failed`, or `manual`
- `download_task_log_id`
- `download_arq_job_id`
- `download_requested_at`
- `download_started_at`
- `download_finished_at`
- `download_error`
- `download_progress_percent`, `download_progress_stage`, `download_progress_updated_at`
  (best-effort, see `docs/guides/assets/api_and_lifecycle.md`)

## Delivery Endpoint

Canonical media delivery endpoint:

```text
GET /media/assets/{id}
```

This endpoint:

- resolves the asset by id
- checks `visibility`
- serves file-backed media only

YouTube assets with downloaded files use dedicated delivery endpoints:

- `GET /media/assets/{id}/download`
- `GET /media/assets/{id}/download/audio`
- `GET /media/assets/{id}/download/video`

The old direct file delivery endpoint is gone:

- `GET /files/{path}` removed

## Internal Storage

Internal storage still uses `storage_path` in the database and on the server.

Example internal values:

- `assets/general/cover.png`
- `assets/anime/pv.mp4`

That internal detail should remain server-side.

## Runtime YouTube Download E2E Check

For manual runtime verification of the YouTube download flow, use:

```bash
uv run e2e youtube
```

For a local Docker-backed runtime, prepare PostgreSQL, Redis, Alembic, and
runtime readiness first:

```bash
./scripts/setup_local_runtime.sh
```

The command starts the API server, ensures the configured admin user can log in,
runs the YouTube E2E script, and stops the server it started. If something
already answers at the base URL it exits non-zero before sending any credentials
(see [A Server Already Answering](#a-server-already-answering-at-the-base-url)).
The check covers:

- admin login
- `/info` YouTube download readiness
- `POST /assets/youtubes`
- `POST /assets/youtubes/{id}/download-request` followed by a queued cancel
  through `PATCH /assets/youtubes/{id}/download` with `download_requested=false`,
  against real ARQ and Redis: `download_task_log_id` / `download_arq_job_id` are
  persisted while `queued` and cleared by the cancel
- for each mode in `--modes` (default: all four modes),
  `POST /assets/youtubes/{id}/download-request` handled by a real ARQ worker,
  polling `download_status` until `downloaded`, then verifying the mode's
  download content URLs with a media byte probe
- a separate throwaway YouTube asset (another built-in sample URL):
  download-request, then `DELETE /assets/youtubes/{id}/download` (`file_deleted`
  true, `download_status` back to `none`, media URLs no longer served). This asset
  is always soft-deleted and purged, even with `--skip-purge`
- `DELETE /assets/items/{id}` soft delete behavior
- `assets.purge` with the created asset's explicit ID. It purges the soft-deleted
  asset immediately; `retention_days=0` does not affect eligibility in this mode.

The download steps enqueue real ARQ jobs, so the check needs Redis,
`config.arq.enable=True`, `config.assets.youtube_download_enabled=True` (both are
set by the default `hook_config()` in a fast-domain checkout, not by
`hook_config_runtime_check`), and a running ARQ worker.
The `download-request` endpoint returns `409` with `YouTube download is disabled`
when `youtube_download_enabled` is false, and `503` when ARQ is not enabled.
Without a worker the queued cancel fails and downloads never leave `queued`.
YouTube downloads no longer go through the task API.

`uv run e2e youtube` starts and stops the ARQ worker itself, but only around the
youtube case and only when it also started the API server. `uv run e2e all`
therefore runs no worker during the video case. With `--no-server` the command
starts no worker: run one before the check, for example
`uv run invoke tasks.worker-start-no-cron` (see the
[ARQ guide](../arq/arq_integration.md)).

The purge step passes explicit asset IDs and targets only the assets created by
the script. A soft-deleted explicit ID is purged immediately, regardless of the
retention window. `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0` affects only
selector-based purges; the `e2e` command applies that override automatically for
the E2E process. Do not use that setting for normal operation.

`youtube_api_key` is not required for this check. YouTube metadata enrichment uses
the API key when configured, but the actual media download is performed by
`yt-dlp` and requires working `yt-dlp`, `ffmpeg`, and `ffprobe` binaries.

Before running this check, follow the [Runtime Dependencies](./README.md#runtime-dependencies)
guidance for supported tools, installation, and readiness verification.

By default the script uses a built-in sample YouTube URL. Use `--sample-index 2`
to select the second built-in sample, or `--youtube-url` to provide an explicit
URL.

If another local project already uses the default port, set a dedicated
fast-domain port before starting the server:

```env
FAST_DOMAIN_SERVER_PORT=8111
```

Then run the command without `--base-url`; it will use the configured port from
runtime config.

### A Server Already Answering At The Base URL

`uv run e2e ...` sends the admin credentials only to a server it started itself.
The setup posts the configured admin e-mail and password to `/auth/login` (and
may create the admin user), so a process that binds the port first would
otherwise receive working admin credentials. If anything already answers at
`--base-url` (a leftover server, another project, or an unrelated local
process), the command exits non-zero before any login request and asks you to
stop that process or choose another port. Passing `--base-url` alone does not
opt in to reusing a running server. The check runs once, just before the
command starts its own server: a process that binds the port in the few seconds
between that check and the server's own bind is not detected, because readiness
is judged by the port answering, not by which process answers.

To reuse a server you manage yourself, pass `--no-server` explicitly (plus
`--base-url` when it is not on the configured port), and run the ARQ worker
yourself as described above. Reuse has these rules:

- The credentials are sent to whatever answers at `--base-url`; the harness does
  not verify the server's identity first. No unauthenticated endpoint can prove
  it: `/info` is admin-only, so it can only be read after logging in, and the
  OpenAPI document describes only the API shape and the default app title,
  which any process can copy. Point `--base-url` at the server you mean,
  preferably on loopback.
- The admin user is created in the configured database only for a server the
  command started itself, or when you also pass `--create-admin`. Without the
  flag, a rejected login (HTTP 400 or 401) fails the run with a message and
  creates nothing. With the flag, the user is created in this checkout's
  database, which must be the one the reused server uses.
- Login requests never follow redirects. A 3xx answer to the login fails the run
  instead of re-sending the credentials elsewhere.

## Runtime Video Verification E2E Check

For manual runtime verification of generic video metadata verification, use:

```bash
uv run e2e video
```

The command starts the API server, ensures the configured admin user can log in,
runs the video verification E2E script, and stops the server it started. Like
`uv run e2e youtube`, it exits non-zero when something already answers at the
base URL unless you pass `--no-server` (see
[A Server Already Answering](#a-server-already-answering-at-the-base-url)). The
check covers:

- admin login
- `/info` assets readiness
- `POST /assets/videos` multipart upload
- `assets.verify` task via `POST /tasks/assets.verify/run?mode=sync`
- final server-measured `width`, `height`, `fps`, `duration_ms`, and `codec`
- media delivery through `GET /media/assets/{id}`
- `DELETE /assets/items/{id}` soft delete behavior
- `assets.purge` with explicit IDs for created assets. Soft-deleted targets are
  purged immediately; `retention_days=0` does not affect eligibility in this mode.

By default the script runs:

- `omitted-video`: upload an MP4 without `fps` / `codec`
- `wrong-video`: upload an MP4 with intentionally incorrect metadata
- `unsupported-video`: confirm webm / mov are rejected by the current `.mp4`-only contract

Run every available case, including mixed video and audio/image regression checks:

```bash
uv run e2e video --cases all
```

The script uses `--fixture-dir` when you want to point it at existing fixture
files. If fixtures are missing and fixture generation is enabled, it creates
minimal files under `data_path/e2e_fixtures/video_verification` with `ffmpeg`.
Use `--no-generate-fixtures` to require pre-existing fixtures.

Required fixture names are:

- `video_mp4_cfr30_h264_aac.mp4`
- `video_mp4_mixedfps_concat.mp4`
- `audio_mp3_sample.mp3`
- `image_png_sample.png`
- `video_webm_vp9.webm`
- `video_mov_prores.mov`

This is a runtime check, not a pytest replacement. Use it when you need to
confirm the real server, upload storage, task API, ffprobe, and purge path work
together.

The direct module entrypoints remain available when a downstream project already
owns server startup and cleanup:

```bash
uv run python -m fast_domain.scripts.video_asset_verification_e2e --cases all
uv run python -m fast_domain.scripts.youtube_asset_download_e2e
```

These scripts never start a server or create an admin user: they only log in at
`--base-url`, so running one directly is itself the explicit choice to send the
admin credentials to that URL. Their login does not follow redirects either.
