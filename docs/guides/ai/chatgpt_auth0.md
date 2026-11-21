# ChatGPT web with Auth0

How a downstream application lets ChatGPT web (custom MCP server / plugin) call
the HTTP MCP mount, with Auth0 as the authorization server. fast-domain is the
OAuth protected resource only; see [External IdP auth](./README.md#external-idp-auth)
for the mechanism, the response table and what is verified.

The mechanism is IdP-neutral. This walkthrough uses Auth0 because it is the first
IdP in use. Which IdP, its registration and who is allowed are deployment policy
and belong to the downstream application's config hook.

> The steps below come from the Auth0 and OpenAI documentation and were **not**
> exercised against a live tenant. Treat the Auth0 dashboard labels as a guide and
> verify each step. Connectivity with the real ChatGPT and Auth0 cannot be
> automated; confirm it after the downstream config lands.

## What ChatGPT does

1. Calls the MCP URL without a token and expects `401` with
   `WWW-Authenticate: Bearer resource_metadata="<url>"`.
2. Fetches the protected resource metadata and reads `resource` and
   `authorization_servers`.
3. Runs authorization code + PKCE (S256) against the authorization server and
   sends `resource=<the metadata resource value>` on the authorize and token
   requests (RFC 8707). The IdP copies that value into the token `aud`.
4. Calls the MCP URL with `Authorization: Bearer <IdP access token>`.

## Setup checklist

1. **Decide the public MCP URL first.** It becomes `resource`, the Auth0 API
   Identifier and the token `aud`. Auth0 treats trailing-slash variants as
   different identifiers and the Identifier cannot be changed later.
2. **Auth0 tenant, Settings > Advanced:** enable "Resource Parameter
   Compatibility Profile" (maps `resource` to the audience) and "Include Issuer
   in Authorization Responses" (RFC 9207).
3. **Auth0 API:** Identifier equal to `resource`, signing algorithm RS256, "Allow
   Offline Access" on.
4. **Client for ChatGPT**, a third-party application. Either manual CIMD
   registration (client id `https://chatgpt.com/oauth/client.json` when RFC 9207
   is on; this is what the `openai-mcpkit` scaffold does) or a static client
   whose id and secret are entered in ChatGPT, with the redirect URI shown on the
   ChatGPT plugin page added to Allowed Callback URLs. Grant the application
   user-delegated access to the API.
5. **Connections:** disable sign-ups. Third-party applications can only use
   domain-level connections.
6. **Create the operator users** and copy each `user_id` into `allowed_subjects`.
7. **Copy `issuer` and `jwks_uri` verbatim** from
   `https://<tenant>/.well-known/openid-configuration`. Confirm that the document
   advertises `code_challenge_methods_supported` with `S256`; ChatGPT refuses the
   server otherwise.
8. **ChatGPT:** a workspace admin or owner creates the plugin with OAuth.
   Business or Enterprise/Edu for full support; Pro for read/fetch tools.
9. **Opaque access token?** If Auth0 returns an opaque (non-JWT) access token,
   the audience was not applied. Recheck steps 2 and 3, or set the tenant Default
   Audience.

## Downstream config hook

Set the values in the application's config hook, not in fast-domain:

```python
from fast_domain.ai.config import McpExternalAuthConfig


def hook_config(config):
    config.ai.enable = True
    config.ai.allow_in_production = True  # explicit production opt-in
    config.ai.external_auth = McpExternalAuthConfig(
        # Step 7: copied verbatim. Auth0 issuers end with "/".
        issuer="https://tenant.example.auth0.com/",
        jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
        # Step 1: the public MCP URL, also the Auth0 API Identifier.
        resource="https://api.example.com/mcp",
        # Step 6: Auth0 user_id values.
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
is proven. No code edit is needed: values go in `.env`, a doctor checks the
setup, and the server log says why a token was rejected.

1. **A stable public HTTPS hostname that forwards to the dev server port.** The
   hostname must not change between runs: `resource` is the Auth0 API Identifier
   and Auth0 cannot change an Identifier afterwards.
2. **Expose only the MCP path and the metadata path, and stop the forwarding after
   the test.**

   > **Warning.** The dev server also serves login, admin APIs and the API docs.
   > Do not publish the whole server. Forward only the MCP path (`/mcp`) and the
   > metadata path (`/.well-known/oauth-protected-resource/mcp`). Stop the
   > forwarding when the test ends.

3. **Put the values in `.env`** (see
   [Environment variables](./README.md#environment-variables)). `ISSUER` and
   `JWKS_URL` are copied from the tenant's
   `https://<tenant>/.well-known/openid-configuration`; `RESOURCE` is the public
   MCP URL of step 1. Startup validation needs a non-empty subject list, so start
   with a placeholder subject and replace it in step 6.

   ```dotenv
   FAST_DOMAIN_AI_ENABLED=true
   FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER=https://<tenant>.auth0.com/
   FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_URL=https://<tenant>.auth0.com/.well-known/jwks.json
   FAST_DOMAIN_AI_EXTERNAL_AUTH_RESOURCE=https://<public host>/mcp
   FAST_DOMAIN_AI_EXTERNAL_AUTH_ALLOWED_SUBJECTS=auth0|placeholder
   # Optional: advertise offline_access in the metadata.
   # FAST_DOMAIN_AI_EXTERNAL_AUTH_SCOPES_SUPPORTED=offline_access
   ```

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
   involving ChatGPT; `[warn]` lines are worth reading. See
   [Diagnosing the setup](./README.md#diagnosing-the-setup-aidoctor).
5. **Create the Auth0 test API and client and the ChatGPT plugin** (the
   [Setup checklist](#setup-checklist) above).
6. **Take the operator `user_id` from the Auth0 dashboard** and set it as
   `ALLOWED_SUBJECTS`. If the first call is rejected with `403`, the server log
   line `MCP external token rejected: subject_not_allowed (sub=...)` shows the
   `sub` that Auth0 really issued; copy that value.
7. **Read the server log when a call is rejected.** Responses stay `401` / `403`
   with generic bodies; the log (INFO) carries the reason:

   | Log line | Likely cause | Fix |
   | --- | --- | --- |
   | `invalid_token (audience): token aud=..., configured resource=...` | The Auth0 API Identifier and `resource` differ, for example by a trailing slash | Compare the logged `aud` with `resource`; the two strings must be equal. The Identifier cannot be changed: create a new API or change `resource` |
   | `bearer token rejected: it is not a JWT` | Auth0 returned an opaque or encrypted access token, so the audience was not applied | Checklist steps 2 and 3 (Resource Parameter Compatibility Profile, API Identifier, signing algorithm RS256), or set the tenant Default Audience |
   | `bearer token rejected: it has another issuer than ...` | `issuer` differs from the token `iss`, usually by the trailing slash Auth0 issuers end with | Copy `issuer` verbatim from the discovery document; `ai.doctor` reports `idp issuer` |
   | `invalid_token (unknown_kid)` | `jwks_url` serves another key set than the one that signed the token, or the key was just rotated (a forced refresh is limited to one per 60 seconds) | Check `jwks_url` (`ai.doctor` reports `idp jwks_uri`); retry after a minute |
   | `invalid_token (expired)` | The token is older than its lifetime plus 60 seconds of leeway, or the server clock is wrong | Retry with a fresh token; check the server clock |
   | `subject_not_allowed (sub=...)` | The Auth0 user is not in `ALLOWED_SUBJECTS` | Copy the logged `sub` (step 6) |
   | `invalid_token (algorithm)`, `(kid)`, `(signature)`, `(not_yet_valid)`, `(missing_claim)`, `(subject)` | The token is not an RS256 access token of this tenant, or lacks a required claim | Compare the Auth0 API signing algorithm and the tenant; the detail names the first failed check |

8. **After the test, whoever ran it updates the "Not verified" list below** with
   what was observed (for example the ChatGPT redirect URI and client id that were
   actually used, and whether `offline_access` was requested). Running the test is
   not part of the change that added this runbook.

## Not verified

- The `resource` value ChatGPT sends when the connection uses Secure MCP Tunnel.
- Whether ChatGPT requests `offline_access` on its own.
