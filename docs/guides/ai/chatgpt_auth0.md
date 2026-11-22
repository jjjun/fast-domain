# ChatGPT web with Auth0

How a downstream application lets ChatGPT web (custom MCP server / plugin) call
the HTTP MCP mount, with Auth0 as the authorization server. fast-domain is the
OAuth protected resource only; see [External IdP auth](./README.md#external-idp-auth)
for the mechanism, the response table and what is verified.

The mechanism is IdP-neutral. This walkthrough uses Auth0 because it is the first
IdP in use. Which IdP, its registration and who is allowed are deployment policy
and belong to the downstream application's config hook.

The checklist and the walkthrough describe the default mount
(`config.ai.external_auth`, served at `config.ai.mount_path`). For an extra mount
of `config.ai.mounts`, read them first and then
[Connecting through an extra mount](#connecting-through-an-extra-mount), which
lists what differs.

> The dev-server walkthrough below was exercised end to end on 2026-11-22: a
> ChatGPT web plugin signed in through an Auth0 Free tenant with a
> pre-registered client, listed the tools and ran one, through a Cloudflare
> Tunnel in front of the fast-domain dev server. The CIMD client path was not
> exercised (the tenant had no CIMD setting). Dashboard labels change often;
> treat them as a guide. Connectivity with the real ChatGPT and Auth0 cannot be
> automated.

## What ChatGPT does

1. Calls the MCP URL without a token and expects `401` with
   `WWW-Authenticate: Bearer resource_metadata="<url>"`.
2. Fetches the protected resource metadata and reads `resource` and
   `authorization_servers`.
3. Runs authorization code + PKCE (S256) against the authorization server and
   sends `resource=<the metadata resource value>` on the authorize and token
   requests (RFC 8707). The IdP copies that value into the token `aud`.
4. Calls the MCP URL with `Authorization: Bearer <IdP access token>`.

What was seen on first contact is listed under
[Observed on first contact](#observed-on-first-contact-2026-11-22).

## Setup checklist

Labels as seen in the Auth0 dashboard (classic navigation) on 2026-11-22.

1. **Decide the public MCP URL first.** It becomes `resource`, the Auth0 API
   Identifier and the token `aud`. Auth0 treats trailing-slash variants as
   different identifiers and the Identifier cannot be changed later.
2. **Tenant.** The tenant created at sign-up can be used. A Free account could
   not create a second tenant ("You have reached the limit for Tenants in your
   current plan"). The tenant name and region cannot be changed later.
3. **Settings > Advanced:**
   - "Resource Parameter Compatibility Profile": on. It maps the RFC 8707
     `resource` parameter to the audience; without it Auth0 issues an opaque
     access token. The Auth0 documentation disagrees about its default, so check
     the toggle.
   - "Include Issuer in Authorization Responses" (RFC 9207): on. It was already
     on in the tenant used for the test, although the documentation says the
     default is off. With it, ChatGPT uses the fixed callback URL
     `https://chatgpt.com/connector_platform_oauth_redirect`.
   - "Dynamic Client Registration (DCR)": leave off.
4. **API** (Applications > APIs > Create API): Identifier equal to `resource`,
   signing algorithm RS256. On its Settings tab, turn on "Allow Offline Access"
   and leave "Application Access Policy" > User-Delegated Access at "All apps
   allowed" (the default), which covers a first-party client.
5. **Client for ChatGPT.** A pre-registered first-party client is the tested
   path:
   - Applications > Applications > Create Application, type "Regular Web
     Applications". Do not mark it as owned by a third party.
   - URLs tab: Allowed Callback URLs is the callback URL shown in the ChatGPT
     dialog (step 9).
   - Connections tab: the database connection on, every other connection off.
   - Credentials tab: authentication method "Client Secret (Post)" (the
     default). The ChatGPT dialog must use the same method (step 9).
   - The client secret is entered in ChatGPT only. fast-domain never needs the
     client id or the secret: it verifies the tokens with the tenant JWKS.

   Alternative, not tested: CIMD. It needs "Client ID Metadata Document
   Registration" under Settings > Advanced (absent in the Free tenant used for the
   test), and a CIMD client is always a third-party application: import
   `https://chatgpt.com/oauth/client.json` (Create Application > Import from
   URL), turn on "Promote Connection to Domain Level" for the database
   connection, and grant the application User-Delegated Access on the API's
   Application Access tab. ChatGPT offers CIMD only when the authorization server
   metadata advertises `client_id_metadata_document_supported`; `ai.doctor`
   reports it under `idp client registration`.
6. **Connections:** Authentication > Database > the database connection,
   "Disable Sign Ups" on. Users created in the dashboard are not affected.
7. **Operator users:** User Management > Users > Create User > "Create via UI"
   (connection, email, password). The `user_id` (`auth0|...`) on the user page
   goes into `allowed_subjects`. The email and password are what the operator
   types on the Auth0 login page when ChatGPT connects; fast-domain never sees
   them.
8. **Copy `issuer` and `jwks_uri` verbatim** from
   `https://<tenant>/.well-known/openid-configuration`. Confirm that the document
   advertises `code_challenge_methods_supported` with `S256`; ChatGPT refuses the
   server otherwise.
9. **ChatGPT:** chatgpt.com/plugins > "+" > "Add custom MCP server". OpenAI
   documents Business and Enterprise/Edu for full support and Pro for read/fetch
   tools.
   - Server URL: the public MCP URL. Authentication: OAuth.
   - In the OAuth advanced settings, choose the registration method that uses
     your own client (Japanese UI: 「ユーザー定義の OAuth クライアント」). The
     dialog says that CIMD and DCR are unavailable when the IdP does not
     advertise them; that is expected with a pre-registered client.
   - Copy the callback URL shown there into the Auth0 client (step 5).
   - Enter the client id and the secret, and set the token endpoint
     authentication method to `client_secret_post`. The dialog defaulted to
     `none`, which sends no secret.
   - Create the plugin, then sign in on the Auth0 page as an operator user.
10. **Opaque access token?** If Auth0 returns an opaque (non-JWT) access token,
    the audience was not applied. Recheck steps 3 and 4, or set Settings >
    General > API Authorization Settings > "Default Audience" to the API
    Identifier (Auth0 warns that this affects every flow of the tenant).

## Downstream config hook

Set the values in the application's config hook, not in fast-domain:

```python
from fast_domain.ai.config import McpExternalAuthConfig


def hook_config(config):
    config.ai.enable = True
    config.ai.allow_in_production = True  # explicit production opt-in
    config.ai.external_auth = McpExternalAuthConfig(
        # Step 8: copied verbatim. Auth0 issuers end with "/".
        issuer="https://tenant.example.auth0.com/",
        jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
        # Step 1: the public MCP URL, also the Auth0 API Identifier.
        resource="https://api.example.com/mcp",
        # Step 7: Auth0 user_id values.
        allowed_subjects=["auth0|0123456789abcdef"],
        # Optional. Advertised in the metadata without a code change.
        scopes_supported=["offline_access"],
    )
    return config
```

- `issuer` must differ from `config.auth.access_token_issuer`; startup fails
  otherwise.
- `config.ai.enable` still requires working fast-domain authentication
  (`config.auth.enable`, JWT key material, an enabled transport). External auth is
  an additional credential path, not a replacement.
- The metadata is served at
  `/.well-known/oauth-protected-resource/mcp` (the well-known prefix followed by
  the path of `resource`). If a reverse proxy rewrites paths, route the public
  URL `https://api.example.com/.well-known/oauth-protected-resource/mcp` to that
  route.
- The path of `resource` normally equals `config.ai.mount_path` (`/mcp` by
  default). Startup does not compare the two for the default mount, because a
  reverse proxy may publish the mount under another path (see
  [Startup validation](./README.md#startup-validation)). A wrong path in
  `resource` is therefore not refused at startup: the public MCP URL answers
  `404`, and `ai.doctor --base-url` reports a failed `challenge` check.
- The Auth0 JWKS fetch is a new outbound HTTP destination. It goes through the
  `auth` egress profile ([Egress Guide](../egress.md)).

## Checks after deployment

- `GET https://api.example.com/.well-known/oauth-protected-resource/mcp` returns
  the JSON document with your `resource` and `issuer`.
- An anonymous `POST https://api.example.com/mcp` returns `401` with
  `WWW-Authenticate: Bearer resource_metadata="..."`.
- A token for an operator in `allowed_subjects` returns `200` on `initialize`; a
  token for any other Auth0 user returns `403`.
- The production security check (`fast_domain.security_check`, see the
  [Security Check Guide](../security_check.md)) reports the MCP check as `PASS`,
  with the mount path and `external_auth configured` in the detail.

## Trying it with the fast-domain dev server

The first real connection (Auth0 and ChatGPT) is meant to run against the
fast-domain dev server, before any downstream application. A fix found on first
contact then stays in one repository, only dev data reaches ChatGPT, and a
downstream application keeps its "MCP off in production" rule until the mechanism
is proven. No code edit is needed: the values come from the environment, a doctor
checks the setup, and the server log says why a token was rejected.

1. **A stable public HTTPS hostname that forwards to the dev server port.** The
   hostname must not change between runs: `resource` is the Auth0 API Identifier
   and Auth0 cannot change an Identifier afterwards. Forward to the port the dev
   server really listens on: `config.server_port`, which `.env` may override
   (`FAST_DOMAIN_SERVER_PORT`). `ai.doctor` uses the same value for its local
   URL.
2. **Expose only the MCP path and the metadata path, and stop the forwarding after
   the test.**

   > **Warning.** The dev server also serves login, admin APIs and the API docs.
   > Do not publish the whole server. Forward only the MCP path (`/mcp`) and the
   > metadata path (`/.well-known/oauth-protected-resource/mcp`). Stop the
   > forwarding when the test ends.

   Running and configuring the forwarder is deployment work outside
   fast-domain. As an example, the Cloudflare Tunnel ingress used for the test
   (cloudflared matches `path` as an unanchored regular expression, so both
   rules are anchored):

   ```yaml
   ingress:
     - hostname: mcp-dev.example.com
       path: ^/mcp$
       service: http://127.0.0.1:<server_port>
     - hostname: mcp-dev.example.com
       path: ^/\.well-known/oauth-protected-resource/mcp$
       service: http://127.0.0.1:<server_port>
     - service: http_status:404
   ```

   - Do not put a login wall (for example Cloudflare Access) in front of the
     hostname: ChatGPT cannot pass it.
   - Edge bot protection that challenges non-browser clients can block ChatGPT
     too. Check the settings that apply to the whole zone.
   - A tunnel process that is killed instead of stopped can stay registered at
     the edge for a while (the public host then answers `502`);
     `cloudflared tunnel cleanup <name>` removes the stale connection.

3. **Set the values** (see
   [Environment variables](./README.md#environment-variables)). They are read
   from the process environment, so put them in `.env` or export them in the
   shell that starts the server (which leaves `.env` untouched). `ISSUER` and
   `JWKS_URL` are copied from the tenant's
   `https://<tenant>/.well-known/openid-configuration`; `RESOURCE` is the public
   MCP URL of step 1. Startup validation needs a non-empty subject list, so start
   with a placeholder subject and replace it in step 6.

   ```dotenv
   FAST_DOMAIN_AI_ENABLED=true
   FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER=https://<tenant>.<region>.auth0.com/
   FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_URL=https://<tenant>.<region>.auth0.com/.well-known/jwks.json
   FAST_DOMAIN_AI_EXTERNAL_AUTH_RESOURCE=https://<public host>/mcp
   FAST_DOMAIN_AI_EXTERNAL_AUTH_ALLOWED_SUBJECTS=auth0|placeholder
   # Optional: advertise offline_access in the metadata.
   # FAST_DOMAIN_AI_EXTERNAL_AUTH_SCOPES_SUPPORTED=offline_access
   ```

   Auth0 tenant domains include the region (for example
   `<tenant>.us.auth0.com`); copy the issuer from the discovery document rather
   than building it.

4. **Start the dev server and run the doctor.**

   ```bash
   uv run invoke ai.doctor --base-url https://<public host> --strict
   ```

   It checks the bundle, the IdP discovery document (issuer, `S256`, endpoints,
   JWKS) and, through the public host, the metadata route and the `401`
   challenge. The `public paths` line prints the two paths the forwarder must
   pass, and the `exposure` check requests other paths of the server through the
   public host and compares the answers with the server's own (the server must be
   reachable at `http://127.0.0.1:<server_port>` from where the doctor runs, or
   pass `--local-url`). It fails when anything else answers. Keep the warning
   above: the doctor proves the probed paths only. Fix every `[fail]` before
   involving ChatGPT; `[warn]` lines are worth reading. With a pre-registered
   client, `idp client registration` reports "predefined client only", which is
   expected. See
   [Diagnosing the setup](./README.md#diagnosing-the-setup-aidoctor). The routing
   checks can run before the Auth0 tenant exists: with a placeholder issuer only
   the `idp` checks fail.
5. **Create the Auth0 test API and client and the ChatGPT plugin** (the
   [Setup checklist](#setup-checklist) above).
6. **Take the operator `user_id` from the Auth0 dashboard** and set it as
   `ALLOWED_SUBJECTS`. If the first call is rejected with `403`, the server log
   line `MCP external token rejected: subject_not_allowed (sub=...)` shows the
   `sub` that Auth0 really issued; copy that value.
7. **Read the server log.** An accepted token logs
   `MCP external token accepted: iss=... sub=...`. Responses to a rejected token
   stay `401` / `403` with generic bodies; the log (INFO) carries the reason:

   | Log line | Likely cause | Fix |
   | --- | --- | --- |
   | `invalid_token (audience): token aud=..., configured resource=...` | The Auth0 API Identifier and `resource` differ, for example by a trailing slash | Compare the logged `aud` with `resource`; the two strings must be equal. The Identifier cannot be changed: create a new API or change `resource` |
   | `bearer token rejected: it is not a JWT` | Auth0 returned an opaque or encrypted access token, so the audience was not applied | Checklist steps 3 and 4 (Resource Parameter Compatibility Profile, API Identifier, signing algorithm RS256), or set the tenant Default Audience (step 10) |
   | `bearer token rejected: it has another issuer than ...` | `issuer` differs from the token `iss`, usually by the trailing slash Auth0 issuers end with | Copy `issuer` verbatim from the discovery document; `ai.doctor` reports `idp issuer` |
   | `invalid_token (unknown_kid)` | `jwks_url` serves another key set than the one that signed the token, or the key was just rotated (a forced refresh is limited to one per 60 seconds) | Check `jwks_url` (`ai.doctor` reports `idp jwks_uri`); retry after a minute |
   | `invalid_token (expired)` | The token is older than its lifetime plus 60 seconds of leeway, or the server clock is wrong | Retry with a fresh token; check the server clock |
   | `subject_not_allowed (sub=...)` | The Auth0 user is not in `ALLOWED_SUBJECTS` | Copy the logged `sub` (step 6) |
   | `invalid_token (algorithm)`, `(kid)`, `(signature)`, `(not_yet_valid)`, `(missing_claim)`, `(subject)` | The token is not an RS256 access token of this tenant, or lacks a required claim | Compare the Auth0 API signing algorithm and the tenant; the detail names the first failed check |

   If token exchange fails in ChatGPT before any token reaches the server,
   compare the token endpoint authentication method in the ChatGPT dialog with
   the Credentials tab of the Auth0 client (checklist steps 5 and 9).
8. **After a test, update the two lists below** with what was observed.

## Connecting through an extra mount

An extra mount ([Extra MCP mounts](./README.md#extra-mcp-mounts)) is one more MCP
URL of the same process, with its own token audience and its own list of allowed
people. To ChatGPT and to Auth0 it is a separate MCP server: everything above
applies once per mount, with the differences below.

> No extra mount has been connected from the real ChatGPT and Auth0 yet. This
> section follows from the mechanism and from the integration tests
> (`tests/integration_tests/ai/test_extra_mounts.py`); the forwarder rules are an
> example that was not run. See [Not verified](#not-verified).

The examples use a mount named `shop-a` at `/stores/shop-a/mcp`, so its public
URL is `https://api.example.com/stores/shop-a/mcp`.

### What is per mount and what is shared

| Item | Per mount or shared |
| --- | --- |
| Public MCP URL = `resource` = Auth0 API Identifier = token `aud` (checklist steps 1 and 4) | Per mount. The path of the URL must equal the mount `path`; startup fails otherwise |
| Auth0 API (step 4) | One API per mount, each with RS256 and "Allow Offline Access" |
| Tenant, Settings > Advanced, the database connection (steps 2, 3 and 6) | Shared. Done once for the tenant |
| `issuer` and `jwks_url` (step 8) | Shared by all mounts of one tenant. The JWKS cache is keyed by URL, so the mounts share one key set |
| Operator users (step 7) | Created once per person. The `user_id` goes into the `allowed_subjects` of each mount that person may use, and into no other list |
| Metadata path | Per mount: `/.well-known/oauth-protected-resource` followed by the mount path, here `/.well-known/oauth-protected-resource/stores/shop-a/mcp` |
| ChatGPT plugin (step 9) | One plugin per mount, with the public URL of that mount as the Server URL |
| Client for ChatGPT (step 5) | Not decided by fast-domain: the guard never sees the client id. Whether one Auth0 client can serve several plugins was not tried |

### Who may enter a mount

The list of allowed subjects of a mount is what keeps a person out of it. The
token audience is not: it only stops a token that was issued for one mount from
being replayed at another (see [Guard](./README.md#guard)).

- With the settings of the checklist (one database connection, User-Delegated
  Access "All apps allowed") nothing in Auth0 limits which user may get a token
  for which API. Expect Auth0 to issue a token for the API of `shop-b` to a
  person who should use only `shop-a`; the `allowed_subjects` of `shop-b` then
  answers `403`. Do not treat "this person has no token for that mount" as a
  barrier.
- Declare a mount that must take nothing but its own people with
  `accept_admin_tokens=False`. A fast-domain admin token then gets `401` there.
- The default mount at `config.ai.mount_path` is always registered; there is no
  switch to turn it off. When only the extra mounts are meant to be reached from
  outside, leave `config.ai.external_auth` unset (the default mount then accepts
  fast-domain admin tokens only and has no metadata route) and do not forward its
  path. When the default mount is public too, keep its `allowed_subjects`
  separate: a person listed there reaches the tools of the default mount.

### Config hook

The hook declares the mount; see [Extra MCP mounts](./README.md#extra-mcp-mounts)
for the fields and the factory contract.

```python
from fast_domain.ai.config import McpExternalAuthConfig, McpMount


def hook_config(config):
    config.ai.enable = True
    config.ai.allow_in_production = True  # one flag for every mount
    config.ai.mounts = [
        McpMount(
            name="shop-a",
            path="/stores/shop-a/mcp",
            app_factory="domains.rakuten.mcp.server:create_mount",
            accept_admin_tokens=False,
            params={"store": "shop-a"},
            external_auth=McpExternalAuthConfig(
                # Step 8: the same two values for every mount of the tenant.
                issuer="https://tenant.example.auth0.com/",
                jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
                # Steps 1 and 4: this mount's public URL and API Identifier.
                resource="https://api.example.com/stores/shop-a/mcp",
                # Step 7: the people of this mount only.
                allowed_subjects=["auth0|0123456789abcdef"],
            ),
        ),
    ]
    return config
```

A deployment that supplies the per-mount values from the environment calls
`apply_ai_mount_env_overrides(config)` in the hook and sets
`FAST_DOMAIN_AI_MOUNT_SHOP_A_EXTERNAL_AUTH_*`; see
[Environment variables for mounts](./README.md#environment-variables-for-mounts).
The `FAST_DOMAIN_AI_EXTERNAL_AUTH_*` variables of the walkthrough configure the
default mount only.

### Forwarder

Each mount adds two public paths: its MCP path and its metadata path. With the
Cloudflare Tunnel of the walkthrough that is one more anchored pair of rules per
mount, before the final `http_status:404` rule:

```yaml
ingress:
  - hostname: api.example.com
    path: ^/stores/shop-a/mcp$
    service: http://127.0.0.1:<server_port>
  - hostname: api.example.com
    path: ^/\.well-known/oauth-protected-resource/stores/shop-a/mcp$
    service: http://127.0.0.1:<server_port>
  - service: http_status:404
```

- `path` is a regular expression: escape a `.` or another special character of
  the mount path.
- The `public paths` line of `ai.doctor --mount shop-a` prints the two paths of
  the mount first, then those of every other mount whose `resource` has the same
  origin, because one forwarder in front of that origin serves them all.
- A rule that passes everything under `/stores/` or under `/stores/shop-a/` is
  reported by the `exposure` check (it probes a sibling of the mount path). A
  rule that matches any name in the middle of the path
  (`^/stores/[^/]+/mcp$`) is not: the doctor does not probe other names. Such a
  rule forwards names that are not mounts, which the server answers with `404`.

### Doctor and checks

Run the doctor once per mount, from the application that declares the mount:

```bash
uv run invoke ai.doctor --mount shop-a --base-url https://api.example.com --strict
```

- Every check of the walkthrough (step 4) then reads the bundle and the path of
  that mount. The first line names the mount.
- A run without `--mount` checks the default mount only. When the default mount
  has no `external_auth` it reports a `[fail]` for `external_auth present`, so
  with `--strict` it exits with status 1 although the extra mounts are fine.
- `mount config` reports, for all mounts at once, what startup would refuse (a
  `resource` path that differs from the mount `path`, overlapping paths, two
  mounts with the same `resource`).

After deployment, the checks of
[Checks after deployment](#checks-after-deployment) apply with the paths of the
mount:

- `GET https://api.example.com/.well-known/oauth-protected-resource/stores/shop-a/mcp`
  returns the document with the `resource` of the mount.
- An anonymous `POST https://api.example.com/stores/shop-a/mcp` returns `401`
  with a `WWW-Authenticate` that points at that metadata URL.
- A token of a person in the mount's `allowed_subjects` returns `200`; a token of
  any other user of the tenant returns `403`; a token that was issued for another
  mount returns `401`.
- The production security check lists each extra mount (name, path, whether
  `external_auth` is configured, `accept_admin_tokens`) in the detail of the MCP
  check.

### Trying it and reading the log

The fast-domain dev server declares no extra mount, so an extra mount is tried
with the dev server of the application that declares it. Steps 1, 2 and 4 to 8 of
[Trying it with the fast-domain dev server](#trying-it-with-the-fast-domain-dev-server)
apply, with the paths, the doctor command and the values of this section; step 3
is replaced by the config hook above.

The guard's log lines of an extra mount end with ` mount=<name>`, so one log
shows which mount accepted or rejected a token:

```text
MCP external token accepted: iss=... sub=... mount=shop-a
MCP external token rejected: subject_not_allowed (sub=...) mount=shop-a
```

The table of step 7 applies with these additions:

| Log line | Likely cause | Fix |
| --- | --- | --- |
| `invalid_token (audience): token aud=..., configured resource=... mount=shop-a` | The plugin was created with the URL of another mount, or the `resource` of the mount and the Identifier of its API differ | Compare the logged `aud` with the `resource` of the mount named in the line |
| `subject_not_allowed (sub=...) mount=shop-a` | The person signed in correctly but is not in the list of this mount (being in the list of another mount does not count) | Add the logged `sub` to the `allowed_subjects` of this mount, if the person should use it |
| `bearer token rejected: it has another issuer than external_auth.issuer of this mount, so this mount accepts external tokens only; ... mount=shop-a` | A JWT of another issuer reached a mount with `accept_admin_tokens=False`: the `issuer` of the mount differs from the token `iss` (trailing slash), or a fast-domain token was sent | Copy `issuer` verbatim from the discovery document. A fast-domain admin token is refused here on purpose |

## Observed on first contact (2026-11-22)

- ChatGPT followed the challenge. After each anonymous `401` it requested the
  metadata URL from `WWW-Authenticate` (the path-suffixed one), and it repeated
  that cycle several times while the plugin was created. Whether it also tried
  the root `/.well-known/oauth-protected-resource` could not be seen: the
  forwarder answered `404` for every other path without logging requests.
- With RFC 9207 on, the callback URL in the ChatGPT dialog was
  `https://chatgpt.com/connector_platform_oauth_redirect`.
- Token endpoint authentication `client_secret_post` worked with the Auth0
  default "Client Secret (Post)".
- The Auth0 access tokens were accepted by the guard on every call; none was
  rejected.
- Under `mcp` 1.x, both ChatGPT sessions that were seen (creating the plugin, and
  one tool run) started with one `POST` of the MCP path that the MCP transport
  answered with `400`, followed by `initialize` (`200`),
  `notifications/initialized` (`202`) and the actual request (`200`). The plugin
  and the tool run were not affected.
  The server log line added for this (see
  [Transport error log lines](README.md#transport-error-log-lines)) named the
  cause on the second test: ChatGPT probes `server/discover` with
  `MCP-Protocol-Version: 2026-07-28` first (the current MCP revision, which has
  no `initialize` handshake). `mcp` 1.x did not know that revision and answered
  `400 Unsupported protocol version: 2026-07-28`; ChatGPT then fell back to
  `initialize`, which costs one extra round trip per session. The server now runs
  `mcp` 2.x and answers the probe itself (`200`, `supportedVersions` with
  `2026-07-28`), and still serves `initialize` clients.
- With `mcp` 2.x the `400` is gone. One tool run from ChatGPT (same plugin and
  tenant, later on 2026-11-22) was three `POST`s of the MCP path, all answered
  `200`: no `400`, no `202`, and no `MCP transport answered` log line. The token
  was accepted on each request and the tool result reached ChatGPT. The server
  does not log the method of a successful request, so the rest is inferred:
  `202` is the answer to `notifications/initialized`, and its absence means
  ChatGPT did not fall back to the `initialize` handshake. ChatGPT sent the
  stored token on the first request of this run, without an anonymous request
  before it.

## Not verified

- The `resource` value ChatGPT sends when the connection uses Secure MCP Tunnel.
- Whether ChatGPT requests `offline_access` on its own, and how it refreshes
  after the access token expires.
- The CIMD client path.
- Which methods ChatGPT sends in a session against `mcp` 2.x (only the status
  codes were seen), and the request sequence when a plugin is created against
  `mcp` 2.x (only a tool run was checked).
- Whether the Auth0 settings used stay available after the tenant's trial of
  paid features ends (the test tenant was in its trial period).
- An extra mount: no plugin has been connected to a mount of `config.ai.mounts`
  through the real ChatGPT, Auth0 and a forwarder. Open points there: whether one
  Auth0 client can serve the plugins of several mounts, whether Auth0 issues a
  token for one API to every user of the tenant (expected from the settings, not
  seen), and the Cloudflare Tunnel rules for a mount path.
