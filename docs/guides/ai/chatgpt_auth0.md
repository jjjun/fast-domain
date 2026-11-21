# ChatGPT web with Auth0

How a downstream application lets ChatGPT web (custom MCP server / plugin) call
the HTTP MCP mount, with Auth0 as the authorization server. fast-domain is the
OAuth protected resource only; see [External IdP auth](./README.md#external-idp-auth)
for the mechanism, the response table and what is verified.

The mechanism is IdP-neutral. This walkthrough uses Auth0 because it is the first
IdP in use. Which IdP, its registration and who is allowed are deployment policy
and belong to the downstream application's config hook.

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
