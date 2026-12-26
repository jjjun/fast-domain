# Assets Configuration

This page describes how the assets feature is turned on and how consumer projects extend it.

## Config Object

`FastDomainConfig.assets` uses `AssetConfig` from `src/fast_domain/assets/config.py`.

Current fields:

- `enable`
- `router_path`
- `model_location`
- `task_packages`
- `arq_definition_packages`
- `purge_retention_days`
- `verification_stale_after_hours`
- `verification_ffprobe_binary`
- `failed_retry_after_days`
- `failed_max_retries`
- `youtube_api_key`
- `youtube_metadata_fetcher`
- `youtube_download_enabled`
- `youtube_download_ytdlp_binary`
- `youtube_download_js_runtime`
- `youtube_download_po_token_provider_enabled`
- `youtube_download_po_token_provider_base_url`
- `youtube_download_po_token_provider_version`
- `youtube_download_player_client`
- `youtube_download_ffmpeg_binary`
- `youtube_download_ffprobe_binary`
- `youtube_download_timeout_seconds`
- `youtube_download_max_file_size_bytes`
- `youtube_download_max_duration_seconds`
- `youtube_download_allow_live_streams`
- `youtube_download_normal_format`
- `youtube_download_audio_format`
- `youtube_download_video_format`
- `youtube_download_fallback_format`
- `youtube_download_audio_ext`
- `youtube_download_container`
- `authenticated_media_cache_control`
- `audio_metadata_verifier`
- `video_metadata_verifier`
- `soft_delete_relation_cleanup`
- `purge_relation_cleanup`
- `thumbnail_allowed_hosts`
- `thumbnail_max_size_bytes`
- `thumbnail_stale_after_hours`
- `thumbnail_sync_parallelism`
- `thumbnail_allowed_formats`
- `site_check_timeout_seconds`
- `site_check_stale_after_hours`
- `site_check_parallelism`
- `external_fetch_allow_private_networks`
- `external_fetch_allowed_hosts`
- `external_fetch_deadline_seconds`
- `external_fetch_max_redirects`
- `external_fetch_max_response_bytes`
- `external_fetch_proxy_required`
- `screenshot_enabled`
- `screenshot_max_size_bytes`
- `screenshot_stale_after_hours`
- `screenshot_viewport_width`
- `screenshot_viewport_height`
- `screenshot_timeout_seconds`
- `screenshot_parallelism`
- `screenshot_java_script_enabled`
- `screenshot_blocked_resource_types`
- `screenshot_allowed_formats`
- `image_max_pixels`
- `image_allowed_extensions`
- `image_allowed_formats`
- `audio_allowed_extensions`

## Default Values

```python
AssetConfig(
    enable=False,
    router_path="fast_domain.assets.api",
    model_location="fast_domain.assets",
    task_packages="fast_domain.assets.tasks",
    arq_definition_packages="fast_domain.assets.arq.arq_defs",
    purge_retention_days=3,
    verification_stale_after_hours=24 * 30,
    verification_ffprobe_binary="ffprobe",
    failed_retry_after_days=7,
    failed_max_retries=5,
    youtube_api_key=None,
    youtube_metadata_fetcher=None,
    youtube_download_enabled=False,
    youtube_download_ytdlp_binary="yt-dlp",
    youtube_download_js_runtime="node",
    youtube_download_po_token_provider_enabled=False,
    youtube_download_po_token_provider_base_url="http://127.0.0.1:4416",
    youtube_download_po_token_provider_version="1.3.2",
    youtube_download_player_client=None,
    youtube_download_ffmpeg_binary="ffmpeg",
    youtube_download_ffprobe_binary="ffprobe",
    youtube_download_timeout_seconds=60 * 30,
    youtube_download_max_file_size_bytes=4 * 1024**3,
    youtube_download_max_duration_seconds=4 * 60 * 60,
    youtube_download_allow_live_streams=False,
    youtube_download_normal_format="bv*+ba/b",
    youtube_download_audio_format="bestaudio/best",
    youtube_download_video_format="bestvideo/best",
    youtube_download_fallback_format=None,
    youtube_download_audio_ext="m4a",
    youtube_download_container="mp4",
    authenticated_media_cache_control="private, no-store",
    audio_metadata_verifier=None,
    video_metadata_verifier=None,
    soft_delete_relation_cleanup=None,
    purge_relation_cleanup=None,
    thumbnail_allowed_hosts=["img.youtube.com", "i.ytimg.com"],
    thumbnail_max_size_bytes=5 * 1024 * 1024,
    thumbnail_stale_after_hours=24 * 30,
    thumbnail_sync_parallelism=1,
    thumbnail_allowed_formats=["JPEG", "PNG", "WEBP"],
    site_check_timeout_seconds=10,
    site_check_stale_after_hours=24 * 7,
    site_check_parallelism=1,
    external_fetch_allow_private_networks=False,
    external_fetch_allowed_hosts=None,
    external_fetch_deadline_seconds=60.0,
    external_fetch_max_redirects=5,
    external_fetch_max_response_bytes=2 * 1024 * 1024,
    external_fetch_proxy_required=False,
    screenshot_enabled=False,
    screenshot_max_size_bytes=10 * 1024 * 1024,
    screenshot_stale_after_hours=24 * 30,
    screenshot_viewport_width=1280,
    screenshot_viewport_height=800,
    screenshot_timeout_seconds=30,
    screenshot_parallelism=1,
    screenshot_java_script_enabled=False,
    screenshot_blocked_resource_types=["media", "font"],
    screenshot_allowed_formats=["PNG", "JPEG"],
    image_max_pixels=50_000_000,
    image_allowed_extensions={".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif"},
    image_allowed_formats=["JPEG", "PNG", "GIF", "WEBP", "AVIF"],
    audio_allowed_extensions={".mp3", ".wav", ".ogg"},
)
```

## What Each Field Means

`enable`
: Enables the feature. When true, `FastDomainConfig.get_router_paths()` resolves and appends `config.assets.router_path`, and `FastDomainConfig.get_model_locations()` resolves and appends `config.assets.model_location`.

`router_path`
: Package path scanned for routers. The default package exposes the `/assets` router and the `/media/assets/...` media routes.

`model_location`
: Package path scanned for SQLAlchemy models.

`task_packages`
: Task package list for invoke discovery. Use `get_task_packages()` when the value may be a string or list.

`arq_definition_packages`
: Arq worker definition package list for assets cron/job discovery.

`purge_retention_days`
: Soft-deleted assets become purge candidates after this many days.
  For runtime checks only, fast-domain's built-in `hook_config()` also accepts
  `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS`. Set it to `0` only in a disposable
  verification environment.

`verification_stale_after_hours`
: Age threshold used by `verify_assets(mode="stale")` when operators want periodic rechecks.

`verification_ffprobe_binary`
: Binary name or absolute path used by the built-in audio/video verifier when project callbacks are not supplied. Stored files are probed with local-file-only input protocols, an allowlisted child environment without proxy settings, a 30-second timeout, and bounded stdout/stderr output. See the [egress subprocess environment](../egress.md#subprocess-environment).

`failed_retry_after_days`
: Default retry window for failed asset maintenance tasks. A failed record is eligible for automatic retry only when it has never been attempted or the last attempt is at least this many days old. The default applies uniformly to verification, link site checks, link screenshots, YouTube thumbnails, and YouTube downloads.

`failed_max_retries`
: Default maximum consecutive retry count for failed asset maintenance tasks. Reaching this count only stops automatic retry selection; it does not set any `*_disabled_at` field.

`youtube_api_key`
: Optional YouTube Data API key. When omitted, YouTube assets still work, but metadata falls back to minimal values derived from the URL and video ID. In fast-domain's built-in runtime, set `FAST_DOMAIN_YOUTUBE_API_KEY` in `.env` or the process environment to populate this setting.

`youtube_metadata_fetcher`
: Optional callback override for YouTube metadata lookup. The current strategy passes `video_id` into this callback and expects a dict containing fields such as `title`, `channel_name` or `channel_title`, `duration_ms` or `duration_seconds`, and `thumbnail_url`. The callback is consulted only when `youtube_api_key` is set: with an empty key it is never called and the fallback metadata is used. An exception raised by the callback (or by the API request) falls back silently to the same minimal metadata; only `ProxyRequiredError` from the egress layer is re-raised.

`youtube_download_enabled`
: Enables `yt-dlp` based YouTube media downloads. The default is `False` because this feature requires operator approval for storage use, network egress, and external binary availability.

`youtube_download_ytdlp_binary`
: Executable name or absolute path for `yt-dlp`.

`youtube_download_js_runtime`
: Node runtime specification passed to `yt-dlp --js-runtimes`. The default `node` requires Node.js 22.0.0 or newer in the worker environment. Set `node:/absolute/path/to/node` when the worker does not resolve Node as `node`.

`youtube_download_po_token_provider_enabled`
: Enables the optional bgutil HTTP PO Token provider. It is disabled by default. When enabled, the provider supplies PO Tokens to whichever YouTube client yt-dlp uses (it does not select a client; see `youtube_download_player_client`), and fast-domain requires matching `bgutil-ytdlp-pot-provider` plugin and provider-server version `youtube_download_po_token_provider_version`. Readiness (plugin discovery plus provider `/ping`) is probed once per asset download rather than once per yt-dlp invocation, and cached separately from `youtube_download_info` under its own short TTL, so a `split_av` download's audio and video stages share one probe (fast-domain#356). For runtime checks, fast-domain's built-in `hook_config()` also accepts `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED` (this setting) and `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_BASE_URL` (`youtube_download_po_token_provider_base_url`); see [Runtime Environment Overrides](../config_hook.md#fast-domain-runtime-environment-overrides).

`youtube_download_po_token_provider_base_url`
: Local HTTP base URL for the bgutil provider server. The control health request is local and bypasses the assets proxy. Token-generation traffic receives the same resolved assets egress proxy as yt-dlp media requests. The provider currently writes generated tokens to standard output, so deploy its Docker container with `--log-driver none` to prevent Docker from persisting them. The URL must not contain credentials (`http://user:secret@host:4416`): yt-dlp can only receive it as a command-line extractor argument, which other local users can read, and the bgutil plugin has no environment variable or file alternative. A URL with userinfo is rejected with `YtdlpConfigurationError` before yt-dlp starts, the provider server probe reports `unavailable` without sending a request, and the production security check `PO Token provider base URL has no credentials` fails. Restrict access to the provider at the network level (loopback, a private network, or a firewall rule) instead.

`youtube_download_po_token_provider_version`
: Exact compatible version required for both the installed Python plugin and the provider server. The default is `1.3.2`. Upgrade the Python package and provider server together: readiness reports `version_mismatch` and provider-mode downloads fail before yt-dlp runs while either side remains on `1.3.1`.

`youtube_download_player_client`
: Optional yt-dlp YouTube player client list, passed as `yt-dlp --extractor-args youtube:player_client=<value>`. The default is `None`: no `player_client` argument is passed and yt-dlp chooses its own clients, with or without the PO Token provider. Set it only to pin clients, for example `"mweb"` (the client fast-domain forced whenever the PO Token provider was enabled before this setting existed) or `"tv,web_safari"`. A pinned client can stop working when YouTube changes its streaming experiments (fast-domain#586: the forced `mweb` client returned HTTP 403 or SABR-only formats while yt-dlp's default clients downloaded the full file), so leave it unset unless a specific client is needed. The value must be a comma-separated list of client names made of letters, digits, `_` and `-` (`^[A-Za-z0-9_-]+(,[A-Za-z0-9_-]+)*$`). An empty string, whitespace, `;`, `=` or `:` is rejected with `YtdlpConfigurationError` before yt-dlp starts, because yt-dlp splits extractor arguments on `;`. There is no environment override; set it from a `config_hook`.

`youtube_download_ffmpeg_binary`
: Executable name or absolute path for `ffmpeg`. `yt-dlp` uses this for merge and audio extraction workflows. See [Runtime Dependencies](./README.md#runtime-dependencies) for the supported version.

`youtube_download_ffprobe_binary`
: Executable name or absolute path for `ffprobe`. Keep this available alongside `ffmpeg` for media probing workflows. See [Runtime Dependencies](./README.md#runtime-dependencies) for the supported version.

`youtube_download_timeout_seconds`
: Timeout used by the built-in `yt-dlp` client for each `yt-dlp` subprocess, not for the whole asset download. A `split_av` download runs the audio and video subprocesses in sequence, and the audio stage may retry once with `youtube_download_fallback_format`, so one asset download can spend up to three times this value (`force` claims treat a `processing` row as stale only after four times this value).

`youtube_download_max_file_size_bytes`
: Optional maximum size for each produced download file. When set, fast-domain
  passes the value to `yt-dlp --max-filesize` and also validates produced files
  before storing them. `None` disables the size cap. The default is `4 * 1024**3`
  (4 GiB); with no cap, an unexpectedly large source (for example a long live
  stream) can otherwise fill the disk before the post-download size check runs,
  since `yt-dlp` writes into `<upload_root>/.tmp` on the same volume as the
  final asset storage (see [Storage Layout](./api_and_lifecycle.md#storage-layout)).
  Set this to `None` explicitly to opt back into unlimited downloads.

`youtube_download_max_duration_seconds`
: Optional maximum source duration in seconds. The default is four hours.
  When set, fast-domain passes `yt-dlp --break-match-filters "duration < N"`
  so an oversize video is rejected before any bytes are downloaded, instead of
  relying on `youtube_download_max_file_size_bytes` after the fact. A rejection
  is classified as a `permanent` failure (see
  [Failed Task Retry Policy](#failed-task-retry-policy)), so the row is
  disabled (`download_disabled_at`/`download_disabled_reason`) rather than
  retried on the next `assets.youtube.download-failed` run. Set this to `None`
  to disable the duration cap; live-stream rejection remains enabled unless
  `youtube_download_allow_live_streams` is also set to `True`.

`youtube_download_allow_live_streams`
: Allows live and previously live YouTube streams when set to `True`. The
  default is `False`; otherwise yt-dlp rejects them with
  `--break-match-filters "!is_live & !was_live"` before downloading media.

`youtube_download_normal_format`
: `yt-dlp` format selector for normal audio+video downloads.

`youtube_download_audio_format`
: `yt-dlp` format selector for audio-only downloads.

`youtube_download_video_format`
: `yt-dlp` format selector for video-only downloads.

`youtube_download_fallback_format`
: Optional progressive format selector retried once after an adaptive GVS 403 or
  unavailable format failure for normal or audio downloads. It does not apply to
  video-only downloads because a progressive format includes an audio track.

`youtube_download_audio_ext`
: Audio extension passed to `yt-dlp --audio-format`.

`youtube_download_container`
: Container passed to `yt-dlp --merge-output-format` for normal downloads. Set to `None` to omit this option.

The `youtube_download_*` keys above (except `youtube_download_enabled`) are the
complete input of the yt-dlp execution layer. Their names, `FAST_DOMAIN_YOUTUBE_*`
env overrides and consumer config hooks are unchanged. At call time
`fast_domain.assets.config.build_ytdlp_settings(config.assets)` maps each key onto
the matching field of `fast_domain.ytdlp.YtdlpSettings` (the key without its
`youtube_download_` prefix), so a runtime change to `config.assets` applies to the
next download and the next `/info` probe. See
[yt-dlp Execution Layer](../ytdlp/README.md).

`authenticated_media_cache_control`
: Cache-Control value for authenticated and admin generic asset media. The default
  `private, no-store` preserves the existing privacy policy. `private, no-cache`
  permits storage while requiring revalidation. A value with `max-age` applies
  only to immutable generic asset media; mutable screenshots, thumbnails, and
  YouTube download URLs use `private, no-cache` instead.

`audio_metadata_verifier`
: Optional callback override for audio verification. The callback receives the resolved stored file path and should return a dict such as `{"duration_ms": 1234}`.

`video_metadata_verifier`
: Optional callback override for video verification. The callback receives the resolved stored file path and should return a dict such as `{"width": 1920, "height": 1080, "fps": 30, "duration_ms": 5432, "codec": "h264"}`.

The built-in ffprobe verifier fails an asset with `ValidationError` when `width`, `height`, `fps` or `duration_ms` is negative, not finite, or above `2**31 - 1` (the 32-bit `INTEGER` columns). Callback results are not range-checked: each asset's result is written inside its own savepoint, so a value the database rejects is rolled back, the asset is recorded as `verification_failed` with the exception class name, and the rest of the batch still runs.

`soft_delete_relation_cleanup`
: Optional async hook called during logical delete. Signature:

```python
async def cleanup(session: AsyncSession, asset_id: int) -> None:
    ...
```

`purge_relation_cleanup`
: Optional sync hook called during purge. Signature:

```python
def cleanup(session: Session, asset_id: int) -> None:
    ...
```

Projects that only need to soft-delete or purge project-owned asset link rows
can use `fast_domain.assets.cleanup.AssetLinkRegistry` from these hooks:

```python
from fast_domain.assets.cleanup import asset_link_registry

asset_link_registry.register(MyAssetLinkModel)
asset_link_registry.register(MyOtherAssetLinkModel, asset_fk="asset_id")


async def soft_delete_cleanup(session: AsyncSession, asset_id: int) -> None:
    await asset_link_registry.async_soft_delete_for_asset(session, asset_id)


def purge_cleanup(session: Session, asset_id: int) -> None:
    asset_link_registry.purge_for_asset(session, asset_id)
```

The registry only knows how to dispatch generic bulk operations by asset foreign
key. Relation meaning, role policy, and any non-link cleanup remain project
responsibilities.

For project maintenance paths that already operate on several asset ids, use
the multiple-asset helpers to keep dispatch to one statement per registered link
model:

```python
asset_link_registry.soft_delete_for_assets(session, asset_ids)
await asset_link_registry.async_soft_delete_for_assets(session, asset_ids)
asset_link_registry.purge_for_assets(session, asset_ids)
```

These helpers de-duplicate ids, use `asset_fk IN (...)`, and return the summed
rowcount from all registered models. Empty id lists return `0` without issuing
statements.

Registered link models must expose the configured asset foreign key and
`deleted_at` for soft-delete cleanup.
`register()` checks only `deleted_at` and raises `AttributeError` immediately
when it is missing, even for a model that is only used for purge. The asset
foreign key is not checked at registration: a missing column raises
`AttributeError` when a soft-delete or purge helper first uses it. The registry
raises instead of silently skipping soft-delete filtering.

`thumbnail_allowed_hosts`
: Host allowlist for automatic YouTube thumbnail downloads. Keep this narrow unless a project-specific metadata fetcher returns other trusted thumbnail hosts.

`thumbnail_max_size_bytes`
: Maximum downloaded thumbnail response size. It also caps manual thumbnail uploads (`PUT /assets/youtubes/{id}/thumbnail`).

`thumbnail_stale_after_hours`
: Age threshold used by thumbnail sync balanced mode when rechecking stale thumbnail records.

`thumbnail_sync_parallelism`
: Maximum number of concurrent thumbnail download attempts inside one task run. The default is `1`, preserving sequential behavior. Values above `1` only parallelize external HTTP/image validation work; DB updates and file persistence still run sequentially on the task session.

`thumbnail_allowed_formats`
: Image formats accepted by thumbnail validation. `image/avif` and `.avif`
  uploads are supported; deployments can include `"AVIF"` here when AVIF
  thumbnails are desired. The default remains unchanged.

`site_check_timeout_seconds`
: Timeout used by link site health checks.

`site_check_stale_after_hours`
: Age threshold used by link site check balanced mode when rechecking stale link records.

`site_check_parallelism`
: Maximum number of concurrent link health-check HTTP requests inside one task run. The default is `1`, preserving sequential behavior. Values above `1` parallelize external HTTP checks only; status writes and retry counters are still committed sequentially.

`external_fetch_allow_private_networks`
: Controls SSRF protection for server-side URL fetches. The default is `False`, which rejects hosts that resolve to non-public IP addresses such as loopback, private, link-local, and metadata-service ranges. Only set this to `True` in a trusted internal deployment where those URLs are intentional.

`external_fetch_allowed_hosts`
: Optional allowlist for server-side URL fetches. When set, only exact host matches are allowed. Leave it as `None` to allow any public host.

`external_fetch_deadline_seconds`
: Overall wall-clock budget for each guarded external fetch, including redirects and response-body streaming. Socket connect/read/write/pool timeouts remain in effect within this budget. Link metadata parsing shares the same budget. The default is `60.0` seconds.

`external_fetch_max_redirects`
: Maximum redirect hops followed by guarded fetch helpers. Each redirect target is validated before the next request.

`external_fetch_max_response_bytes`
: Maximum response body size for lightweight HTML metadata fetches such as link preview extraction.

`external_fetch_proxy_required`
: Deprecated compatibility setting for the `assets` egress profile. Use `config.egress.profiles["assets"].proxy_required` instead. It remains supported for one release and still fails closed when no proxy is usable. fast-domain's built-in `hook_config()` also accepts `FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED` (truthy/falsy values only; anything else raises `ValueError`); see [Runtime Environment Overrides](../config_hook.md#fast-domain-runtime-environment-overrides). For YouTube downloads, credentialed proxy credentials remain in the child environment and are never put on the command line; ffmpeg-fetched HTTPS media may egress directly. When that matters, use an unauthenticated proxy reachable only from the worker network or a local forwarding proxy that adds credentials.

`screenshot_enabled`
: Enables Playwright-based link screenshot sync. The default is `False`.

`screenshot_max_size_bytes`
: Maximum file size accepted by the manual screenshot upload (`PUT /assets/links/{id}/screenshot`). It is not applied to Playwright captures.

`screenshot_stale_after_hours`
: Age threshold used by screenshot sync balanced mode when rechecking stale screenshot records.

`screenshot_viewport_width`
: Playwright viewport width for link screenshot capture.

`screenshot_viewport_height`
: Playwright viewport height for link screenshot capture.

`screenshot_timeout_seconds`
: Page navigation and screenshot timeout.

`screenshot_parallelism`
: Maximum number of concurrent Playwright screenshot capture attempts inside one
  batch run. The default is `1`, preserving sequential capture through one
  shared browser. Values above `1` are opt-in and parallelize browser context
  capture for candidate and explicit-ID batches; DB updates, retry counters,
  file persistence, and commit/rollback handling are still applied sequentially
  in candidate order on the task session.

`screenshot_java_script_enabled`
: Enables page JavaScript during screenshot capture. The default is `False`.
  Enable it only for a documented capture mode that requires it; WebSockets,
  WebRTC, QUIC, and direct UDP remain disabled.

`screenshot_blocked_resource_types`
: Playwright resource types blocked during link screenshot capture. The default blocks `media` and `font` requests. Every allowed browser request still passes through the external fetch guard.

Screenshot HTTP and WebSocket guards are installed on the browser context before
the first page is created, so popup pages and their first request are covered.
Redirects are followed inside the guarded HTTP fetch: each target is validated,
and redirect loops and hops beyond `external_fetch_max_redirects` are rejected.
Chromium receives only the final response. Because that response fulfills the
original request, the page URL stays at the original URL and relative
subresources resolve from there rather than from the redirect destination.

`screenshot_allowed_formats`
: Image formats accepted by the manual screenshot upload (`PUT /assets/links/{id}/screenshot`). Playwright captures are always stored as PNG and are not checked against this list.

`image_max_pixels`
: Maximum pixel count (`width * height`) accepted by the shared Pillow-based image validation in `fast_domain.assets.services.image_validation`. It applies to every image asset upload (`POST /assets/images` and `get_or_create_uploaded_image_asset` when it creates a new asset), whether or not the caller supplies width and height. It also applies to manual thumbnail and screenshot uploads, to downloaded YouTube thumbnails, and to every image downloaded by `SyncAssetIngestionService.create_or_link_image_from_url`. `create_or_link_image_from_bytes` called directly applies it only when `width` or `height` is not greater than zero; see [Image URL Ingestion](./upload_field_resolution.md#image-url-ingestion). Playwright screenshot captures are not checked against it.

`image_allowed_extensions`
: File extensions (lowercase, with the leading dot) accepted for an image asset upload through `POST /assets/images` and `get_or_create_uploaded_image_asset`. For these uploads the set replaces `config.files.allowed_extensions`; the declared MIME type must still be listed in `config.files.allowed_mime_types`. `SyncAssetIngestionService` does not use this setting and checks the filename against `config.files.allowed_extensions`. See [Uploaded Media Validation](./README.md#uploaded-media-validation).

`image_allowed_formats`
: Image formats, as uppercase Pillow format names, accepted when an image asset is created through `POST /assets/images` or `get_or_create_uploaded_image_asset`. The staged file is checked against this list on every create, whether or not width and height are supplied. Thumbnails and screenshots use their own lists (`thumbnail_allowed_formats`, `screenshot_allowed_formats`), and `SyncAssetIngestionService` does not use this setting.

`audio_allowed_extensions`
: File extensions (lowercase, with the leading dot) accepted for an audio asset through `POST /assets/audios` and `AssetCreateService.create_audio_asset_from_bytes`. Adding an extension does not by itself admit another audio format: the declared MIME type and the detected content signature must each be `audio/mpeg`, `audio/wav`, or `audio/ogg`, a list that is fixed in `fast_domain.assets.services.audio_validation`.

## Failed Task Retry Policy

The failed maintenance tasks share one retry policy:

- `assets.verify-failed`
- `assets.link.check-sites-failed`
- `assets.link.sync-screenshots-failed`
- `assets.youtube.sync-thumbnails-failed`
- `assets.youtube.download-failed`

Each task supports:

- `limit`: maximum records processed in one run
- `retry_after_days`: override for `config.assets.failed_retry_after_days`
- `max_retries`: override for `config.assets.failed_max_retries`
- `force`: when true, ignore retry window, max retries, and disabled flags

Only `mode="failed"` applies the retry window, maximum retry count, and `*_disabled_at` filter. `mode="all"` and explicit `asset_ids` runs ignore `*_disabled_at`; reaching `max_retries` does not automatically set it. The one automatic exception is YouTube downloads: when `yt-dlp` reports a `permanent` failure (for example a private, removed, or members-only video, or a video rejected by `youtube_download_max_duration_seconds`), the download is marked `failed` and fast-domain sets `download_disabled_at` and `download_disabled_reason="permanent"` instead of updating `download_attempted_at` and `download_retry_count`. Use the other disabled fields only for explicit permanent stops made by an operator or a project-specific maintenance flow.

The failed task families keep separate metadata:

| Task | Attempted field | Retry count field | Disabled fields |
|------|-----------------|-------------------|----------------|
| `assets.verify-failed` | `verification_attempted_at` | `verification_retry_count` | `verification_disabled_at` / `verification_disabled_reason` |
| `assets.link.check-sites-failed` | `site_check_attempted_at` | `site_check_retry_count` | `site_check_disabled_at` / `site_check_disabled_reason` |
| `assets.link.sync-screenshots-failed` | `screenshot_attempted_at` | `screenshot_retry_count` | `screenshot_disabled_at` / `screenshot_disabled_reason` |
| `assets.youtube.sync-thumbnails-failed` | `thumbnail_attempted_at` | `thumbnail_retry_count` | `thumbnail_disabled_at` / `thumbnail_disabled_reason` |
| `assets.youtube.download-failed` | `download_attempted_at` | `download_retry_count` | `download_disabled_at` / `download_disabled_reason` |

Successful processing resets the corresponding retry count to `0`. Failed processing increments the corresponding retry count and updates the attempted timestamp.

Asset retry maintenance is available through three Invoke tasks:

- `assets.retry-backlog` reports retrying, exhausted, and abandoned row counts.
- `assets.abandon-exhausted` sets the disabled timestamp and reason on exhausted failed rows. It defaults to a dry run; pass `--execute` to write changes. The default reason is `retry_exhausted`; `permanent` is reserved for the YouTube download failure path.
- `assets.reinstate-abandoned` clears disabled fields and resets retry counts. It defaults to a dry run; pass `--execute` to write changes. YouTube downloads disabled with reason `permanent` are skipped unless `--include-permanent` is set.

Each task accepts an optional `--kind` filter. Values use the job-log vocabulary: `verification`, `link_site_check`, `link_screenshot_sync`, `youtube_thumbnail_sync`, and `youtube_download`. A comma-separated list selects multiple kinds.

Link site checks, screenshots, and YouTube thumbnail syncs persist their
`*_attempted_at` timestamp in a committed transaction before starting external
work. Candidate queries sort never-attempted records first, then sort by the
oldest attempted timestamp and asset ID. If a worker stops during a fetch, the
next run therefore gives untouched records priority before retrying that
record.

## External Fetch Security

The assets feature performs server-side HTTP requests for link metadata, link site checks, image ingestion from URL, YouTube metadata, and thumbnail sync.

Link metadata uses Python's `html.parser`; CPython deployments must use 3.12.11
or newer to include the parser hardening for CVE-2025-6069. Metadata parsing
also runs in a bounded worker and must finish within
`external_fetch_deadline_seconds`.

By default, these fetches:

- allow only `http` and `https`
- resolve DNS before fetching
- reject non-public network addresses
- validate every redirect target before following it
- support optional host allowlists

This protection is intended to prevent SSRF through asset URLs. Consumer projects that need to fetch private URLs must explicitly opt in with `external_fetch_allow_private_networks=True` and should combine that with a narrow `external_fetch_allowed_hosts` list.

Asset fetches use the guarded transport in
`fast_domain.egress.httpx_client`. Unless a proxy is configured for
the `assets` egress profile, the transport resolves and validates the target
host at TCP connect time, then
connects to that validated IP while preserving the original hostname for HTTP
`Host`, TLS SNI, and certificate verification. This reduces the DNS rebinding
window for link metadata, link site checks, image ingestion from URL, YouTube
metadata, thumbnail sync, and Playwright screenshot route fulfillment.
Playwright screenshot contexts block service workers and
fulfill routed document/subresource requests with guarded server-side fetches
instead of allowing Chromium to continue the request directly.

In production, prefer explicit `external_fetch_allowed_hosts` values for every
feature that fetches user-controlled URLs, and run workers with network egress
restrictions so they cannot reach metadata services or private control planes.

### Outbound Proxy

By default every guarded asset fetch egresses **directly** from the worker host.
Ambient `HTTP_PROXY` / `HTTPS_PROXY` variables do **not** apply to them: the
guarded client supplies an explicit transport, and httpx skips environment
proxies whenever a custom transport is given. Routing asset egress through a
proxy is done with `config.egress.profiles["assets"]`; the deprecated
`external_fetch_proxy_required` setting still works for one release.

When it is set, the proxy carries:

| Path | Proxied by the `assets` egress profile |
| --- | --- |
| Image ingestion from URL | Yes |
| Link metadata / preview | Yes |
| Link site health check | Yes |
| YouTube Data API metadata | Yes |
| YouTube thumbnail sync | Yes |
| Playwright screenshot route fulfillment | Yes |
| Playwright browser out-of-band traffic | Yes, via the Chromium launch proxy |
| `yt-dlp` media download | Yes — credentialed proxies may not cover ffmpeg-fetched HTTPS media; see `external_fetch_proxy_required` above |
| A consumer-supplied `youtube_metadata_fetcher` callback | **No** — it replaces the guarded fetch entirely |
| A consumer-supplied `SyncAssetIngestionService(request_session=...)` | **No** — the injected client short-circuits the guarded builder, so neither the proxy nor `external_fetch_proxy_required` applies |

Configure `config.egress.profiles["assets"]` instead of process-wide proxy
variables. fast-domain passes that proxy to `yt-dlp`; process-wide variables
can reroute unrelated paths, including authentication.

The `yt-dlp` child process does not inherit the full worker environment: it
receives an allowlisted copy (`PATH`, locale and CA-bundle variables, and
similar) plus the resolved assets proxy variables, so secrets such as the
database URL or auth keys are never exposed to it or to the `ffmpeg`/node
processes it spawns. Fast-domain keeps at most 1,000 non-progress stdout lines
and 2,000 stderr lines for failure diagnostics, with each line limited to
4,096 characters. When a proxy is resolved, yt-dlp receives it through the
child environment's proxy variables; proxy credentials are never put on the
command line. Ambient `NO_PROXY` / `no_proxy` are omitted so matching hosts
cannot bypass the proxy. Every yt-dlp invocation uses `--ignore-config`, so
system and user config files cannot set `--proxy` or `--no-proxy`; download
options come from fast-domain settings and command-line arguments. See
[egress subprocess environment](../egress.md#subprocess-environment).

The last two rows above are consumer-owned override seams: a project that
supplies its own fetcher or session is responsible for that path's egress.

**Proxy mode changes what protects you.** A forward proxy performs the target's
name resolution itself, so connect-time IP pinning cannot be retained:

- Retained: the `http`/`https` scheme allowlist, `external_fetch_allowed_hosts`,
  the pre-flight public-address check, redirect re-validation, and response size
  caps. For `https` targets the TLS identity of the real target also survives —
  the proxy sees only `CONNECT host:443` and cannot intercept without a trusted
  certificate.
- Exposed to the proxy: everything about an `http` target. The guard permits
  `http`, and such a request is forwarded in absolute form, so the proxy sees
  the full URL, headers and body and can rewrite the response. Combine the
  proxy with an `https`-only upstream policy if that matters.
- Delegated to the proxy: connect-time IP pinning and with it DNS-rebinding
  containment. The in-process public-address check becomes advisory — a host
  that resolves public for the worker but private inside the proxy's own DNS
  view will be reached. Use a proxy that denies private and link-local
  destinations, resolves target names with its own resolver, and enforces DNS
  rebinding protection with no exempt hostnames. Relaxing any of these
  safeguards, such as by configuring an outbound-subnet allowlist or exempt
  hostname list, voids the containment delegated to the proxy.

The proxy endpoint itself is exempt from the private-address check, by exact
`(host, port)` match against this setting only, so a loopback proxy works
without relaxing `external_fetch_allow_private_networks`.

Failure is closed: once a proxy is configured there is no direct-connection
fallback, so an unreachable proxy, a refused `CONNECT`, or a `407` fails the
fetch rather than egressing directly. Note that a dead proxy consumes the full
image-download retry budget before the error surfaces.
A destination refused by proxy policy can likewise surface as a generic proxy
`500` or timeout, indistinguishable from an ordinary asset download failure;
check the proxy's own log when downloads begin failing after it is enabled.

If the deployment can instead place the worker inside the proxy's network
namespace or container network, prefer that: it covers `yt-dlp` and Chromium
uniformly and keeps connect-time IP pinning intact, because no HTTP proxy sits
in the path.
This requires every other worker dependency to be reachable from inside that
namespace. Opening the proxy firewall to reach host-published services removes
the egress filtering that makes proxy mode safe in the first place.

## Screenshot Worker Security

Link screenshot sync uses Playwright when `config.assets.screenshot_enabled=True`.
Because this executes browser navigation from a worker process, it is intentionally
opt-in.

Current safeguards:

- the initial page URL is validated by the external fetch guard before Chromium is started
- browser subresource requests are intercepted and validated with the same guard
- configured resource types such as `media` and `font` are aborted
- the browser context is created without extra permissions
- screenshot tasks process items sequentially by default within the current worker task
- `screenshot_parallelism>1` can parallelize capture contexts, but persistence
  remains sequential and should be used only with conservative task limits

Production recommendation:

- run screenshot workers in a container or host with restricted egress
- keep `external_fetch_allow_private_networks=False` unless private targets are intentional
- use `external_fetch_allowed_hosts` for narrow allowlists when possible
- keep task `limit` conservative for scheduled runs
- keep `screenshot_parallelism=1` unless the worker host has enough CPU, memory,
  browser process capacity, and outbound I/O headroom

## How Enabling Works

The generic assets feature is not enabled by default at the config object level.

Consumer projects can enable it in their config hook. `fast-domain` itself also enables it from its own `hook_config()` so the built-in runtime exposes the assets router, models, and tasks. The built-in `fast-domain` runtime also enables `config.assets.youtube_download_enabled=True`; consumer projects still keep the default `False` unless their own hook opts in.

When enabled:

- router discovery includes `config.assets.router_path`
- model discovery includes `config.assets.model_location`
- task discovery includes resolved `config.get_task_packages()` (feature auto-add + deduplicate)

This means `config.py` alone is not the whole story. Final behavior depends on the config hook flow described in [Config Hook Guide](../config_hook.md).

Consumer projects can override the setting in their config hook when they want to enable the feature or customize related callbacks.

## Example Consumer Hook

```python
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    config.assets.enable = True
    config.assets.purge_retention_days = 7
    config.assets.verification_stale_after_hours = 24 * 14
    config.assets.youtube_api_key = "..."
    config.assets.task_packages = ["fast_domain.assets.tasks"]

    def audio_verifier(path):
        return {"duration_ms": 1234}

    def video_verifier(path):
        return {
            "width": 1920,
            "height": 1080,
            "fps": 30,
            "duration_ms": 5432,
            "codec": "h264",
        }

    async def soft_delete_cleanup(session, asset_id: int) -> None:
        # Delete or detach project-specific relations here.
        ...

    def purge_cleanup(session, asset_id: int) -> None:
        # Hard-delete project-specific relations here.
        ...

    config.assets.soft_delete_relation_cleanup = soft_delete_cleanup
    config.assets.purge_relation_cleanup = purge_cleanup
    config.assets.audio_metadata_verifier = audio_verifier
    config.assets.video_metadata_verifier = video_verifier
    return config
```

## Hook Placement Rule

The generic core stays asset-centric:

- Generic asset row lifecycle belongs in `fast-domain`
- Project relation cleanup belongs in the consumer project
- Generic asset link cleanup dispatch can use `fast_domain.assets.cleanup`

If a behavior depends on project-only tables or relation meaning, inject it through the cleanup hooks instead of adding it to `fast_domain.assets`.

## YouTube Metadata Modes

There are two current modes:

1. `youtube_api_key` is set:
   The strategy calls YouTube Data API v3 unless `youtube_metadata_fetcher` is provided. If the lookup (or the fetcher) raises, the strategy silently falls back to the same minimal metadata as mode 2; only `ProxyRequiredError` is re-raised.
2. `youtube_api_key` is not set:
   The strategy still creates assets, but uses fallback metadata with empty title/channel and a derived thumbnail URL. `youtube_metadata_fetcher` is never called in this mode.

## Task Discovery Note

The asset tasks are discovered from `src/fast_domain/assets/tasks/assets/`. That
package is the source of the task names; `uv run invoke --list` prints the names
registered under the current configuration. The package currently exposes:

- `assets.purge`
- `assets.restore`
- `assets.verify`
- `assets.verify-failed`
- `assets.retry-backlog`
- `assets.abandon-exhausted`
- `assets.reinstate-abandoned`
- `assets.link.check-sites`
- `assets.link.sync-screenshots`
- `assets.link.check-sites-failed`
- `assets.link.sync-screenshots-failed`
- `assets.youtube.sync-thumbnails`
- `assets.youtube.sync-thumbnails-failed`
- `assets.youtube.download`
- `assets.youtube.download-failed`
- `assets.youtube.delete-downloads`

`assets.retry-backlog`, `assets.abandon-exhausted`, and
`assets.reinstate-abandoned` are described under
[Failed Task Retry Policy](#failed-task-retry-policy).

`assets.purge` accepts:

- `limit` to cap selector-based purge candidates
- `asset_ids="1,2,3"` to purge specific soft-deleted assets immediately
- `retention_days` to override the retention window for selector-based purge
  in one task execution; it does not affect explicit IDs
- cron execution at 19:15 with default arguments (retention from `purge_retention_days`)

The public maintenance tasks below default to `mode="balanced"` and accept `new`, `stale`, `all`, and `failed` for explicit selector-based runs:

- `assets.verify`
- `assets.link.check-sites`
- `assets.link.sync-screenshots`
- `assets.youtube.sync-thumbnails`

`assets.youtube.download` is not a balanced task: it defaults to `mode="new"` and accepts only `new`, `failed`, and `all` (see below).

When `asset_ids` is supplied, the explicit IDs are processed directly and balanced candidate selection is bypassed.

For link site checks, link screenshots, YouTube thumbnail syncs, and YouTube
downloads, `mode` is ignored when `asset_ids` is supplied. A missing ID or an ID
for another asset type is reported as `not_found`; soft-deleted assets of the
expected type are reported as `skipped_deleted`.

`assets.restore` supports an interactive CLI flow when `asset_ids` is omitted, but non-interactive callers such as API execution should still pass `asset_ids` explicitly.

`assets.verify` supports:

- `asset_ids="1,2,3"` for explicit rechecks (bypasses balanced, processes given IDs directly)
- `limit` (optional, defaults to 100) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 19:00

`assets.link.check-sites` supports:

- `asset_ids="1,2,3"` for explicit checks (bypasses balanced)
- `limit` (default `50`) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 19:30

`assets.link.sync-screenshots` supports:

- `asset_ids="1,2,3"` for explicit screenshot syncs (bypasses balanced)
- `limit` (default `50`) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 20:00

`assets.youtube.sync-thumbnails` supports:

- `asset_ids="1,2,3"` for explicit thumbnail syncs (bypasses balanced)
- `limit` (default `100`) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 20:30

`assets.youtube.download` supports:

- `asset_ids="1,2,3"` for explicit downloads
- `limit` (default `10`) for selector-based execution
- `mode="new"` by default
- `mode="failed"` or `mode="all"` for explicit maintenance runs (`balanced` and `stale` are rejected with `ValueError`; `mode` is ignored when `asset_ids` is supplied)
- `force=True` to process explicit `asset_ids` even when not requested, and to override manual skip behavior
- no default cron schedule

`assets.youtube.delete-downloads` supports:

- `asset_ids="1,2,3"` (required) to delete the downloaded media files owned by the selected YouTube assets without deleting the assets
- `queued`, `processing`, and `manual` downloads are skipped, and unknown or non-YouTube ids are reported as `not_found`
- API-enabled and item-scoped, like `assets.youtube.download`
- no default cron schedule

Client-initiated requests should use
`POST /assets/youtubes/{item_id}/download-request`. That endpoint enqueues
`assets.youtube.download` for the single asset with `force=false`; the steps it
performs and their order are listed under
[YouTube Download Lifecycle](./api_and_lifecycle.md#youtube-download-lifecycle).
It rejects assets in `manual` download status; use the invoke task directly with
explicit `force=True` only for operator-controlled overrides. Worker execution
transitions the asset through `processing` to `downloaded` or `failed`.

`YoutubeDownloadService` does not add service-internal parallel download
workers. Control concurrent YouTube downloads at the deployment layer with ARQ
worker concurrency, queue separation, and the task `limit`. This keeps
download process count, disk I/O, temporary file cleanup, and failure
persistence bounded by worker/task configuration instead of one service call
starting many heavyweight `yt-dlp` processes.

Failed task variants support the shared failed retry policy described above. Their default limits are:

- `assets.verify-failed`: `limit=50`
- `assets.link.check-sites-failed`: `limit=30`
- `assets.link.sync-screenshots-failed`: `limit=30`
- `assets.youtube.sync-thumbnails-failed`: `limit=50`
- `assets.youtube.download-failed`: `limit=10`

Their cron times are:

- `assets.verify-failed`: 19:00
- `assets.link.check-sites-failed`: 19:45
- `assets.link.sync-screenshots-failed`: 20:15
- `assets.youtube.sync-thumbnails-failed`: 20:45
- `assets.youtube.download-failed`: no default cron schedule

`assets.purge` (not a failed variant) also has a cron: it runs daily at 19:15 with default arguments. fast-domain evaluates these schedules in UTC, independent of the worker host's system timezone.

For create-time async verification, run the standard Arq worker entrypoint
`fast_domain.arq.worker.WorkerSettings`.

The current split is:

- `verify_asset_job`
  - normal Arq job for per-asset queue execution
- `assets.verify`
  - invoke task with `arq_cron` (19:00), balanced new + stale
- `assets.verify-failed`
  - invoke task with `arq_cron` (19:00), retries failed records using the shared failed retry policy

`src/fast_domain/assets/arq/arq_defs.py` registers only `verify_asset_job` as a
normal ARQ job. The `assets.verify` and `assets.verify-failed` Invoke tasks and
their `arq_cron` schedules are registered in
`src/fast_domain/assets/tasks/assets/__init__.py`.

When assets are enabled, `fast-domain` loads the Invoke tasks through the
effective task discovery config.
