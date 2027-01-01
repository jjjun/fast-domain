# Production Guide

This guide summarizes production-facing defaults that should be reviewed before
deploying a package that uses fast-domain.

## Uvicorn Entrypoint

`uv run invoke server` uses `fast_domain.run:main`.

- `config.exec_env == "dev"` enables uvicorn reload.
- Any other `config.exec_env` value, including `prod` and `production`, disables uvicorn reload.
- `FAST_DOMAIN_DISABLE_RELOAD` set to `1`, `true`, `yes`, or `on` (case-insensitive)
  also disables reload when `config.exec_env == "dev"`. It is read by
  `fast_domain.run` directly, not through the config hook.
- The server binds to `0.0.0.0` and uses `config.server_port`.
- Uvicorn resource knobs are passed from `config.uvicorn_timeout_keep_alive`,
  `config.uvicorn_limit_concurrency`, and `config.uvicorn_backlog`.
- `config.uvicorn_forwarded_allow_ips` is passed as uvicorn's
  `forwarded_allow_ips`. See [Client IP And Trusted Proxies](#client-ip-and-trusted-proxies).

For production, set `EXEC_ENV=prod` or set `config.exec_env = "production"` in
the consumer project's `CONFIG_HOOK`.

Review these settings for API deployments with many short-lived clients:

```python
def hook_config(config):
    config.exec_env = "production"
    config.set_uvicorn_timeout_keep_alive(2)
    config.set_uvicorn_limit_concurrency(500)
    config.set_uvicorn_backlog(512)
    return config
```

The same values can be set through environment variables:

```env
FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE=2
FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY=500
FAST_DOMAIN_UVICORN_BACKLOG=512
```

These environment variables and the derived concurrency limit are applied by
`apply_server_env_overrides()`, which the built-in
`fast_domain.config_hook:hook_config` calls. A consumer project with its own
config hook must call `apply_server_env_overrides(config)` from
`fast_domain.config_hooks.server` for them to take effect.

## Repom EXEC_ENV Upgrade Note

This is a historical note, written on 2026-10-01 for fast-domain#423. It
describes a one-time upgrade step and matters only for a deployment whose
fast-domain checkout is older than the repom update named below.

repom commit e0e518e (included in fast-domain since the submod/repom bump to
5228f21) normalizes `prod` and `production` (ignoring case and surrounding
whitespace) as production environments. Before upgrading, check these changes:

- If PostgreSQL is used with `EXEC_ENV=production` and `postgres.database` is
  not set explicitly, the selected database changes from `<db_name>_dev` to
  `<db_name>`. Before the upgrade, verify which database contains the active
  data. Migrate it or set `postgres.database` explicitly before upgrading.
- Remote PostgreSQL connections use the production default `sslmode`, weak
  `sslmode` values are rejected, and repom destructive commands are refused.
- Unknown `EXEC_ENV` values now warn and use development database defaults for
  PostgreSQL and SQLite. An unknown value's SQLite path changes from
  `<prefix>.sqlite3` to `<prefix>_dev.sqlite3`.

See [Invoke Configuration](./invoke/configuration.md#exec_env) for the
`EXEC_ENV` setting example.

## Runtime FD Diagnostics

`GET /info/fds` is an admin-only diagnostic endpoint. It reports the current
process fd or handle count, the soft/hard fd limit when available, and
connection counts grouped by status, protocol, and local port. Use it during
incidents to distinguish idle keep-alive pressure from long-lived streaming
connections and other open descriptors.

The same breakdown is printed by `uv run fast-domain-info`.

## File Descriptor Budget

Set the service manager fd limit above the worst-case per-worker demand:

```text
fd_limit >= uvicorn_limit_concurrency + database_pool + redis_pool + workers +
            open_files + safety_margin
```

For a single API worker, reserve at least one fd per concurrent client
connection, plus database and Redis sockets, log files, subprocess pipes, and a
safety margin of 20-30 percent. When `apply_server_env_overrides()` runs and
`uvicorn_limit_concurrency` is unset after explicit config and environment
overrides, it derives `floor(RLIMIT_NOFILE soft limit * 0.5)` and clamps it to
`[128, 8192]` on platforms that expose `RLIMIT_NOFILE`. Platforms without
`RLIMIT_NOFILE` leave the value unset.

For production, prefer setting both:

- `FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY` below the service fd soft limit when
  the deployment needs a fixed ceiling instead of the derived default.
- The service manager fd limit, for example systemd `LimitNOFILE`, above that
  calculated budget.

## Request Body Size Limits

`create_app()` enforces `config.files.max_request_body_bytes` in ASGI middleware
before route handlers parse request bodies. The default is
`config.files.max_file_size + 1 MiB` (51 MiB with the default 50 MiB per-file
limit). The total includes multipart framing, form fields, and every file in
the request. Set a positive value to choose another total limit, or set `0` to
disable the overall cap; `None` keeps the derived default. Existing per-file
upload checks remain active.

JSON and urlencoded bodies have lower caps, because FastAPI parses them before
authentication and rate limits run: `config.files.max_json_body_bytes` (default
2 MiB) and `config.files.max_urlencoded_body_bytes` (default 256 KiB). `0`
disables one of them, and the overall cap then applies alone. A route that
declares its own cap with `body_limited_route_class()` uses that cap instead;
the auth routes that read a body use 64 KiB. Before an upgrade, look for routes
that accept larger JSON or urlencoded bodies and declare a route cap for them.
See [Files Guide: Size Limits](./files/README.md#size-limits) for how a request
is classified.

These caps do not cover `multipart/form-data` on upload routes: such a body is
still parsed up to the overall cap before the caller is authenticated.

Configure a reverse-proxy or ingress request-size cap as well. It can reject an
oversized upload before the request reaches the Python worker; keep its limit
at least as high as the application limit when requests accepted by the app
must also pass the proxy.

## Docs And OpenAPI Exposure

The default app keeps development-friendly docs endpoints enabled:

- `config.docs_url = "/docs"`
- `config.redoc_url = "/redoc"`
- `config.openapi_url = "/openapi.json"`

Disable them in production when the schema should not be publicly exposed:

```python
def hook_config(config):
    config.exec_env = "production"
    config.docs_url = None
    config.redoc_url = None
    config.openapi_url = None
    return config
```

If a consumer project needs OpenAPI for internal tooling, expose it behind the
project's own authentication, network policy, or gateway policy rather than
relying on the framework default route as a public endpoint.

## CORS

The default CORS origins are local development origins:

```python
[
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
```

Set production origins explicitly:

```python
def hook_config(config):
    config.cors_allow_origins = ["https://app.example.com"]
    config.cors_allow_credentials = True
    config.cors_expose_headers = ["X-CSRF-Token"]
    return config
```

Avoid wildcard origins when credentials are enabled.

## Cookie CSRF And Reverse Proxies

Cookie-authenticated unsafe requests require a trusted browser origin and a
one-time `X-CSRF-Token`. Set `config.auth.csrf_trusted_origins` to each browser
origin that is allowed to make credentialed mutations. CORS origins do not
replace this list.

Leave `config.auth.csrf_trust_forwarded_origin=False` unless the application is
behind a trusted proxy which strips inbound forwarding headers and sets
`Forwarded` or `X-Forwarded-Proto` plus `X-Forwarded-Host` itself. Always use
HTTPS and keep `config.auth.cookie_secure=True` for production cookie auth.
The proxy must replace these headers, not append client-supplied values. The
production security check warns when this option is enabled. uvicorn's
trusted-proxy handling (next section) rewrites only the request scheme from
`X-Forwarded-Proto` for trusted peers; it does not rewrite the host.

## Client IP And Trusted Proxies

`fast_domain.run` (and therefore `uv run invoke server`) leaves uvicorn's
`proxy_headers` enabled, so uvicorn resolves `request.client.host` before the
application runs. Login and registration rate limits key on that value; an IPv6
client is keyed by its /64 network (see
[Login Rate Limit Contract](./auth/README.md#login-rate-limit-contract)).

- uvicorn reads `X-Forwarded-For` only when the connecting peer is in its
  trusted-proxy list, then picks the right-most address that is not itself
  trusted. A proxy that appends to the header is handled correctly, and a peer
  outside the list is keyed by its own address whatever header it sends.
- The list is `config.uvicorn_forwarded_allow_ips` when set, else the
  `FORWARDED_ALLOW_IPS` environment variable, else `127.0.0.1`. It is a
  comma-separated list of IP addresses and CIDR ranges.
- `*` trusts every peer, so any client that reaches the listener chooses its own
  client address. So does a zero-length prefix such as `0.0.0.0/0` or `::/0`.
  The production security check warns when the effective value contains either,
  or an entry that is not an IP address or CIDR range. It reads only the value
  `fast_domain.run` passes to uvicorn.

Recommended setup for a BFF or reverse proxy on loopback, with other clients
calling the API directly:

- Keep `config.auth.login_rate_limit_trust_forwarded_for=False`.
- Set `FORWARDED_ALLOW_IPS=127.0.0.1,::1` when the proxy may connect over IPv6;
  the default list is IPv4 loopback only, and a `::1` peer outside the list is
  keyed as `::/64`.
- Direct clients, such as LAN services, are keyed by their own peer address.

A config hook can set the same list:

```python
def hook_config(config):
    config.uvicorn_forwarded_allow_ips = "127.0.0.1,::1"
    return config
```

`config.auth.login_rate_limit_trust_forwarded_for=True` is only for servers that
do not resolve proxy headers themselves, such as a non-uvicorn ASGI server or
uvicorn with `proxy_headers=False`. It makes fast-domain use the first
`X-Forwarded-For` value from every peer that reaches the listener, bypassing
uvicorn's peer check. When it is required, the listener must be reachable only
through the proxy, and the proxy must replace `X-Forwarded-For`, not append
client input; nginx `$proxy_add_x_forwarded_for` appends client input. The
production security check warns when this option is enabled.

## Related Security Settings

For authenticated deployments, also review:

- `config.auth.secret_key`
- `config.auth.cookie_secure`
- `config.auth.cookie_httponly`
- `config.auth.csrf_enabled`
- `config.auth.csrf_trust_forwarded_origin`
- `config.auth.login_rate_limit_trust_forwarded_for`
- `config.uvicorn_forwarded_allow_ips` / `FORWARDED_ALLOW_IPS`
- `config.auth.allow_user_registration`
- `config.auth.allow_user_registration_in_production`
- `config.assets.external_fetch_allow_private_networks`
- `config.errorlog.persist_synchronously` (test only; production rejects it, see
  the [Error Log Guide](./errorlog.md))

See [Auth Guide](./auth/README.md) for the production auth baseline.

Sensitive built-in HTTP features require working authentication in every
environment, not only when `config.exec_env` is set to a production value.
`config.validate_http_security()`, which `create_app()` calls, checks exactly
these four features:

- AI MCP (`config.ai.enable`; the production security check fails unless
  `config.ai.allow_in_production=True` opts in, see the
  [AI Guide](./ai/README.md#external-idp-auth))
- task administration (`config.tasks.enable`)
- error-log tools (`config.errorlog.enable`)
- runtime information (`config.info.enable`)

Application assembly rejects these features if authentication is disabled,
missing JWT key material, or has no enabled transport. Do not use
`CHANGE_THIS_SECRET_KEY` or `admin123`; both are rejected in all environments.

## Asset External Fetches

When `assets` is enabled, some features perform server-side fetches for
user-controlled URLs, including link checks, link screenshots, thumbnail sync,
and image ingestion from URL.

For production:

- keep `config.assets.external_fetch_allow_private_networks=False`
- set `config.assets.external_fetch_allowed_hosts` wherever the allowed upstreams
  are known
- run workers in an OS or container network policy that permits only approved
  public TCP egress and blocks loopback, RFC1918, link-local, metadata-service,
  private control-plane, UDP, and WebSocket destinations

For asset fetches, fast-domain uses a guarded transport that, unless
`config.egress.profiles["assets"].proxy_url` is set, resolves and validates the
target host at TCP connect time, then connects to the validated IP while
preserving the original hostname for HTTP `Host`, TLS SNI, and certificate
verification. This covers link metadata, link site checks, YouTube metadata,
thumbnail sync, image ingestion from URL, and Playwright screenshot route
fulfillment.

Guarded asset fetches egress **directly** by default. Ambient `HTTP_PROXY` /
`HTTPS_PROXY` do not apply to them, because the guarded client supplies an
explicit transport and httpx skips environment proxies in that case. To route
asset egress through a VPN or filtering proxy, set
`config.egress.profiles["assets"]` to an `EgressProfile` with `proxy_url` and
`proxy_required=True`. The legacy `AssetConfig.external_fetch_proxy_required`
field remains supported during the migration. `yt-dlp` receives this proxy in
its child environment; do not set
process-wide proxy variables for fast-domain.

Proxy mode moves connect-time IP pinning and DNS-rebinding containment to the
proxy: the target's name resolution happens there, so the in-process
public-address check becomes advisory and a split-horizon DNS view inside the
proxy can reach hosts the worker considers public. Use a proxy that enforces
its own egress policy; see the Outbound Proxy section of the assets guide,
`docs/guides/assets/configuration.md`, for the properties it must have. Where
the deployment can put the worker inside the proxy's network namespace or
container network instead, prefer that — it covers `yt-dlp` and Chromium
uniformly and keeps connect-time pinning intact. This requires every other
worker dependency to be reachable from inside that namespace. Opening
the proxy firewall to reach host-published services removes the egress
filtering that makes proxy mode safe in the first place.

Screenshot workers also disable JavaScript by default and abort browser
WebSockets. Chromium is launched with WebRTC and QUIC disabled, but deployment
egress policy remains required defense in depth because browser features and
their network behavior evolve independently of the guarded HTTP transport.

Host allowlists and network policy are still part of the production SSRF
baseline, not optional hardening.

## Security Checks

`fast_domain.security_check` can verify many of the settings above from code.
fast-domain ships no invoke task or CLI for it; a consumer project calls it from
its own script or CI step.

- `run_security_check_report()` does everything in one call. It runs the
  built-in checks and the project-specific checks, prints the report, and
  returns `1` when any result is `FAIL` and `0` otherwise. The caller turns
  that value into its exit code, for example with
  `raise SystemExit(run_security_check_report())`.
- A project that wants to choose the checks or handle the results itself calls
  `get_builtin_security_checks()`, `get_configured_security_checks(config)`, and
  `run_security_checks()`, then decides how to react to `FAIL` results.

Project-specific checks are registered through
`config.security_check.check_packages`. See the
[Security Check Guide](./security_check.md) for the API, the result format, and
the built-in checks.

## Dependency Audit

Run [Dependency Audit Guide](./dependency_audit.md) before release and against
the final deployment image.
