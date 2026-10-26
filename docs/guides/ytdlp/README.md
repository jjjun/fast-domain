# yt-dlp Execution Layer Guide

`fast_domain.ytdlp` runs `yt-dlp` and probes the tools it depends on. It is
infrastructure, in the same category as `fast_domain.egress` and
`fast_domain.redaction`: there is no feature declaration and no config toggle.
The YouTube download lifecycle (claim, progress, storage, retry, API, tasks)
stays in `fast_domain.assets`; see [Assets Guide](../assets/README.md).

The package exists so that the execution layer can be understood and tested
without the application around it. It is a boundary inside fast-domain, not a
separate distribution. Origin: fast-domain#565.

## What It Owns

| Module | Owns |
| --- | --- |
| `settings.py` | `YtdlpSettings` (frozen; fields mirror `AssetConfig.youtube_download_*` without the prefix) and `ProxySpec` |
| `video_id.py` | `extract_video_id`, `is_valid_video_id`, `canonical_youtube_url` |
| `errors.py` | `DownloadFailureKind`, `DownloadError`, `YtdlpConfigurationError`, `classify_download_failure`, `sanitize_download_error` |
| `client.py` | `DownloadMode`, `DownloadResult`, `YtdlpClient`: command construction, the bounded streaming runner, the progress template parser, process-tree kill |
| `probe.py` | `ToolStatus` and the uncached tool probes: version parsing, the in-venv check, the 90 day yt-dlp staleness constant, the ffmpeg 6.1.1 and node 22 floors, bgutil plugin discovery and `/ping` |
| `__init__.py` | Re-exports the names above |

`fast_domain.process_control` holds the child-process helpers
(`ProcessIdentity`, `capture_process_identity`, `close_process_identity`,
`get_subprocess_process_group_kwargs`, `kill_process_group` and the Windows
helpers they need). `fast_domain.invoke.subprocess_runner` imports and
re-exports them, so existing importers such as `fast_domain.arq.launcher` are
unchanged.

## Public API

```python
from fast_domain.ytdlp import (
    DownloadMode, ProxySpec, YtdlpClient, YtdlpSettings,
)

client = YtdlpClient(
    YtdlpSettings(audio_format="bestaudio"),
    proxy=ProxySpec(server="http://127.0.0.1:8888"),  # or None
    subprocess_env={"PATH": "..."},
)
result = client.download(
    "dQw4w9WgXcQ",              # a video id, not an asset model
    mode=DownloadMode.AUDIO_ONLY,
    output_dir=output_dir,
    on_progress=lambda percent, stage: ...,
)
```

- `YtdlpClient` reads no global configuration. The caller supplies the
  settings, the resolved proxy and the child environment, and the client
  snapshots the environment at construction.
- `ProxySpec.server` never carries credentials. When `has_credentials` is true
  the client omits `--proxy` (and logs a one-time warning) because the
  credentialed proxy reaches yt-dlp only through `subprocess_env`.
- No yt-dlp argv element carries a credential from the settings. A proxy with
  credentials is omitted from the argv as above. The PO Token provider base URL
  (`YtdlpSettings.po_token_provider_base_url`) is passed as the
  `youtubepot-bgutilhttp:base_url=` extractor argument, which is the plugin's only
  option, so it must not contain userinfo: with the provider enabled, a URL such as
  `http://user:secret@host:4416` (also a scheme-less `user:secret@host`) makes
  `download` raise `YtdlpConfigurationError` (a `ValueError`) before any subprocess
  starts. `probe_bgutil_server` reports such a URL as `unavailable` without sending
  a request, and keeps the displayed URL redacted. Restrict access to the provider at
  the network level instead of with credentials.
- `download` validates the video id and raises `ValueError` before any
  subprocess starts. Failures that yt-dlp reports raise `DownloadError`, whose
  `kind` (`DownloadFailureKind`) drives retry handling.
- The client does not probe PO Token readiness. The caller decides when to
  check it (see below).
- `probe.youtube_probes(settings, env)` returns zero-argument probes for every
  tool in report order. `probe_youtube_tools` runs them one after another; an
  async caller can run them concurrently in worker threads.
  `probe_po_token_provider(settings)` probes only the provider plugin and
  server, and `probe_ffprobe(binary, env)` probes one binary. No probe caches.

## Import Boundary

`fast_domain.ytdlp` and `fast_domain.process_control` may import:

- the standard library, `psutil` and `httpx`
- `yt_dlp`, lazily, for plugin discovery
- `fast_domain.redaction` and `fast_domain.process_control`

They must not import `fast_domain.config`, `fast_domain.assets`,
`fast_domain.egress`, `fast_domain.info`, `fast_domain.invoke`,
`fast_domain.arq`, `fast_domain.files`, `fast_domain.auth`, `sqlalchemy`,
`fastapi`, `starlette` or `arq`.

`tests/unit_tests/ytdlp/test_import_boundary.py` parses every module under
`src/fast_domain/ytdlp/` plus `src/fast_domain/process_control.py` and fails on
a forbidden import, including function-local ones. It also imports
`fast_domain.ytdlp` in a fresh interpreter and asserts that no
`fast_domain.config`, `assets`, `egress`, `info` or `invoke` module was loaded.

`fast_domain.redaction` reads the `errorlog` redaction settings lazily when
`fast_domain.config` is already available and otherwise falls back to its
defaults, so the probes' output sanitization works without the application.

## How The Assets Feature Adapts To It

- `fast_domain.assets.config.build_ytdlp_settings(assets_config)` maps the
  `youtube_download_*` keys onto `YtdlpSettings`. Key names, env overrides
  (`FAST_DOMAIN_YOUTUBE_*`) and consumer config hooks are unchanged. A test
  fails if a new `youtube_download_*` key has no settings field or if the
  `YtdlpSettings` defaults drift from the `AssetConfig` defaults.
- `fast_domain.assets.services.ytdlp_runtime` provides:
  - `build_ytdlp_client()`: resolves the `assets` egress profile into a
    `ProxySpec`, builds the child environment with
    `build_subprocess_egress_env`, and builds the client from the current
    config. `ProxyRequiredError` propagates from here, before any subprocess
    starts.
  - `ensure_po_token_provider_ready()`: uses the cached
    `collect_po_token_provider_info` and raises when the provider plugin or
    server is not `ok`.
- `YoutubeDownloadService` builds a client per `_download_model` call when no
  `download_client` was injected, so runtime config and egress changes apply to
  the next download. When `youtube_download_po_token_provider_enabled` is set
  it calls `ensure_po_token_provider_ready()` once per asset download, so a
  `split_av` download's stages share one probe (fast-domain#356). An injected
  client is used as given and is neither rebuilt nor probed.
- `YoutubeStrategy.extract_video_id`, `is_valid_video_id` and
  `canonical_youtube_url` keep their public static signatures and delegate to
  `fast_domain.ytdlp.video_id`.

## How The Info Feature Adapts To It

`fast_domain.info.runtime_tools` builds `YtdlpSettings` from `config.assets`,
builds the child environment with `build_subprocess_env`, calls the probes,
converts each `ToolStatus` to `RuntimeToolInfo` field by field, and keeps the
caching and `YoutubeDownloadInfo` aggregation. The `/info` JSON and
`asset-runtime-check info --json` output are unchanged. See
[Runtime Info Guide](../info/README.md).

## Testing

Tests live in `tests/unit_tests/ytdlp/` and build `YtdlpSettings` and
`ProxySpec` directly, so they do not monkeypatch `config.assets`.
`tests/support/ytdlp.py` provides `make_client` and the fake `Popen` and stream
helpers. Patch `fast_domain.ytdlp.client.subprocess.Popen` to intercept the
child process.

Adapter behavior is tested in `tests/unit_tests/assets/test_ytdlp_runtime.py`
and `tests/integration_tests/assets/test_youtube_download_service.py`. See
[Assets Testing](../testing/assets_testing.md).

Changes to the command line, the progress template, failure classification or
the process-tree kill logic are yt-dlp changes: run `uv run e2e youtube` as
well (see [Assets Testing](../testing/assets_testing.md#large-assets-change-verification)).
