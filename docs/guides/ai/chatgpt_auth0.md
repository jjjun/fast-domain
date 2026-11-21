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

## Not verified

- The `resource` value ChatGPT sends when the connection uses Secure MCP Tunnel.
- Whether ChatGPT requests `offline_access` on its own.
