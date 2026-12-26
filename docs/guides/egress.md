# Egress Guide

`fast_domain.egress` is a shared subsystem, not a declared feature. It controls
the route an outbound HTTP request takes; it does not enable routes, tasks, or
models.

## Layers and profiles

Asset fetches use three layers: URL admission, connect-time IP pinning, and
egress routing. Auth uses route-only clients because its Google endpoints are
operator-configured rather than user supplied. Route-only clients always install
an explicit transport, so they do not consult ambient `HTTP_PROXY` or
`HTTPS_PROXY` values.

Profiles are opt-in per path. Supported names are `assets` and `auth`. A missing
profile is direct egress; profiles never inherit from a global default. Configure
one explicitly when needed:

```python
from fast_domain.egress.config import EgressProfile

config.egress.profiles["assets"] = EgressProfile(
    proxy_url="http://127.0.0.1:8888",
    proxy_required=True,
)
```

The legacy `AssetConfig.external_fetch_proxy_required` field remains
supported for assets only. Its effective value is mirrored to the assets
egress profile at initialization.

## Coverage

| Path | Profile | Guarded | Proxy capable |
| --- | --- | --- | --- |
| Asset URL fetches and screenshots | `assets` | Yes | Yes |
| YouTube metadata and thumbnails | `assets` | Yes | Yes |
| `yt-dlp` media downloads | `assets` | N/A | Yes; credentialed proxy limitations apply to ffmpeg HTTPS media |
| PO Token provider health probe (`GET /ping` on `config.assets.youtube_download_po_token_provider_base_url`; sent only while `config.assets.youtube_download_po_token_provider_enabled` is set, when runtime information is collected and before a YouTube download) | None | No | No; `trust_env=False`, the request ignores ambient proxy env |
| Stored-media `ffprobe` verification | None | N/A | No; input protocol is limited to local files |
| Google OAuth token exchange and JWKS | `auth` | Route-only | Yes, explicitly configured |
| MCP external IdP JWKS (`config.ai.external_auth.jwks_url`, and the `external_auth.jwks_url` of each mount in `config.ai.mounts`) | `auth` | Route-only | Yes, explicitly configured |
| Auth doctor JWKS probe | None | No | Not profile-routed; follows ambient proxy env |
| `ai.doctor` IdP requests (discovery document and `config.ai.external_auth.jwks_url`, or the `external_auth` of the mount chosen with `--mount`) | `auth` | Route-only | Yes, explicitly configured |
| `ai.doctor --base-url` probes (metadata `GET`, anonymous `POST` of the MCP path, anonymous exposure probe `GET`s of paths that are not public) | None | No | Not profile-routed; follows ambient proxy env |
| `ai.doctor --base-url` local request (anonymous `GET` of the same probe paths at the server itself, `--local-url`, default `http://127.0.0.1:<server_port>`) | None | No | No; `trust_env=False`, a loopback request ignores ambient proxy env |

fast-domain passes the assets proxy to the `yt-dlp` child process itself. Do not
set process-wide proxy variables to configure fast-domain egress: they can alter
unrelated libraries. The invoke subprocess runner intentionally remains outside
this model because it executes consumer task code.

Guarded asset HTTP requests use per-operation socket timeouts and an overall
wall-clock budget from `config.assets.external_fetch_deadline_seconds` (default
`60.0` seconds). The budget covers redirects and response-body streaming, so a
server that keeps a response open by sending small chunks cannot hold a fetch
open indefinitely. Async paths cancel the request when the budget expires;
synchronous streaming paths check the budget between chunks.

## Playwright screenshot requests

Screenshot capture installs HTTP and WebSocket route handlers on the browser
context before creating its first page. The context handlers also cover popup
pages and their first request. WebSocket requests are closed, and HTTP requests
are fetched through the guarded assets client.

The guarded fetch follows HTTP redirects itself. It resolves relative
`Location` values, validates every target against URL admission, the address
policy, the optional host allowlist, and connect-time IP pinning, and stops at
the configured redirect limit or a repeated URL. Only the final response is
fulfilled to Chromium, so Chromium never receives a redirect it could follow
outside the guard.

The final response is fulfilled for the original browser request URL. The page
URL therefore remains the original URL after an in-fetch redirect, and relative
subresources resolve against that original URL rather than the redirect
destination.

The screenshot sync service uses async Playwright routing even when capture
parallelism is `1`. This lets the page navigation timeout continue while a
guarded route fetch is waiting. The compatibility sync route handler also checks
the external fetch deadline while reading response chunks.

The link site-check, screenshot, and YouTube thumbnail cron jobs set their arq
timeout from the configured fetch deadline multiplied by each job's default
batch limit. These maintenance candidate queries put never-attempted records
first, then order by the oldest attempted timestamp. Each record's attempt
timestamp is committed before its external work begins, so an interrupted run
does not repeatedly select the same stalled record ahead of untouched work.

Link metadata parsing uses `html.parser` in a worker with the same deadline.
CPython deployments must use version 3.12.11 or newer for the parser hardening
for CVE-2025-6069.

### Subprocess environment

`egress.subprocess_env.build_subprocess_egress_env` never hands a `yt-dlp`
child (or the `ffmpeg`/node processes it spawns) the full API/worker process
environment. It copies only an allowlist of operationally necessary variables
(`PATH`, locale and CA-bundle variables, temp-dir variables, and similar) plus
the profile's proxy variables when one is configured, so database URLs, auth
secrets, and API keys never reach the child's process tree. The shared
`build_subprocess_env` helper uses the same allowlist and omits all proxy
settings; ffprobe verification and runtime tool version checks use this helper.
Callers that need another named variable to pass through can request it with
`extra_keys=`.

When an assets profile proxy is configured, yt-dlp receives it through the
child environment's proxy variables. For a proxy without credentials, fast-domain
also passes the validated `scheme://host:port` through `--proxy`, which lets
yt-dlp forward it to ffmpeg for HTTPS media requests. Proxy credentials are
never placed on a subprocess command line. For a credentialed proxy, fast-domain
keeps credentials in the child environment and omits `--proxy`; ffmpeg-fetched
HTTPS media may then egress directly. When that matters, use an unauthenticated
proxy reachable only from the worker network, or a local forwarding proxy that
adds credentials.

The child environment omits ambient `NO_PROXY` / `no_proxy` so matching hosts
cannot bypass the proxy. Every yt-dlp invocation also uses `--ignore-config`, so
system and user config files cannot set `--proxy` or `--no-proxy` or override
fast-domain's egress route. Command arguments are not logged, and failure
diagnostics pass through `fast_domain.ytdlp.errors.sanitize_download_error` to
mask proxy credentials.

Stored-media ffprobe runs use `-protocol_whitelist file`, a child environment
without proxy settings, a 30-second timeout, a 4 MiB stdout limit, and a 4 KiB
stderr limit. Exceeding the stdout limit fails verification and terminates the
child. The yt-dlp client keeps at most 1,000 non-progress stdout lines and
2,000 stderr lines for failure diagnostics; each retained line is limited to
4,096 characters.

Non-HTTP infrastructure connections, including PostgreSQL, Redis (including
`auth.rate_limit_redis_url`), and arq, are outside the egress model and
are never affected by profiles.
