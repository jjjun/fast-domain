# Security Policy

This policy is shared review context for Codex, Claude, and human maintainers. It describes what security reviews should examine; it is not evidence that a control works, a security assessment, or a certification. Review results and finding details follow the reporting rules below.

## System and Scope

fast-domain is a Python framework that consumer projects use to assemble FastAPI applications, CRUD endpoints, authentication, file and asset handling, invoke tasks, Arq workers, diagnostics, and optional MCP tools. Consumer config hooks, extensions, installed extras, and deployment choices affect the reachable surface.

This policy covers fast-domain source, tests, supported project/build configuration, CI and agent configuration when relevant to repository or supply-chain integrity, and fast-domain's use of dependencies. Implementation facts belong in the existing [guides](docs/guides/README.md).

At reviewed revision `c292366442dd4274107d8d3fe145cf315b0765dd` (2026-10-07), the imported effective config resolved router packages `fast_domain.auth.api`, `fast_domain.invoke.api`, `fast_domain.assets.api`, and `fast_domain.info.api`; task packages `fast_domain.auth.tasks`, `fast_domain.tasks`, `fast_domain.invoke.tasks`, `fast_domain.arq.tasks`, `fast_domain.assets.tasks`, and `fast_domain.info.tasks`; model locations `fast_domain.auth`, `fast_domain.invoke`, and `fast_domain.assets`; and Arq definitions `fast_domain.assets.arq.arq_defs`. Auth, tasks, Arq, assets, and info were enabled; AI and errorlog were disabled. `create_app(routers=load_routers())` found nine routers. The app factory also directly included `/files/upload` when auth was enabled and `/`; FastAPI docs routes were enabled. There was no ASGI mount in this observed app. This is a checkout snapshot, not a consumer deployment guarantee. A consumer can pass additional routers and mounts, change configuration, add tenant mounts, and enable optional features. In particular, enabling AI adds a guarded HTTP MCP ASGI mount at `config.ai.mount_path` and the `ai.doctor` CLI task. Setting `config.ai.external_auth` makes that mount accept access tokens of an external IdP and adds an unauthenticated protected resource metadata route (RFC 9728). Each entry of `config.ai.mounts` adds one more guarded mount whose MCP server is built by consumer code, with its own metadata route when the entry has an `external_auth` bundle. None of these routes existed in the snapshot, which had AI disabled.

`submod/` (currently `submod/repom`) is a separate repository governed by its own nested `SECURITY.md`. This root policy covers how fast-domain uses that dependency, not the dependency's source. Do not infer a security guarantee for repom or basekit from this policy.

## Threat Model and Trust Boundaries

Reviewers distinguish these actors and boundaries:

- Anonymous HTTP callers can reach only routes actually exposed by the effective app and deployment. An MCP mount with an `external_auth` bundle adds an unauthenticated protected resource metadata route; that route and the guard's `401` challenge disclose the mount's `resource` URL, the IdP issuer URL, and the advertised scopes by design.
- Authenticated users, tenant users, and default-tenant platform admins have different identities and privileges. A tenant-authenticated user is not automatically authorized for a business record or an admin operation.
- An external IdP principal is a caller that presents an access token issued by the IdP named in an MCP mount's `external_auth` bundle. It is not a fast-domain user: it has no role, tenant, or `auth_users` row, and only MCP guards accept its token. A principal that the guard accepts reaches every tool the mount serves, the same set a fast-domain admin token reaches there.
- The external IdP is a trusted party for each mount that names it. Its signing keys decide which tokens verify, and its issuance policy decides who can obtain a token for which audience; fast-domain neither sees nor enforces that policy. Whoever controls the IdP tenant or its signing keys can mint a token for any allowed subject.
- A remote MCP client (for example ChatGPT web) acts with the authority of the token it presents. The server instructions (`config.ai.instructions`), the tool list and every tool result returned to it, including the images a tool returns (`ToolResult.images`) and the result's `_meta` (`ToolResult.meta`, data for a view), leave the deployment and are processed by that client's operator. An image is untrusted input to the model that reads it (text inside the picture); fast-domain checks only its declared type and size (`config.ai.tool_image_max_bytes`), not what it shows. A registered resource (`@mcp_resource` or a toolset's resource, for example the HTML of an MCP App view) is served to any caller the mount accepts and runs in the client's sandboxed frame; its `meta.ui.csp` decides what the view may connect to, and fast-domain does not inspect the HTML. A tool's annotations (`ToolAnnotations`, for example `readOnlyHint`) are hints that a client may use to decide when it asks its user for a confirmation: they are neither an authorization nor a limit on what a tool returns, and fast-domain does not check that a tool behaves as it is annotated. The built-in log tools are annotated as read-only, so a client may call them without asking, including with `include_raw=true`.
- Trusted operators control deployment configuration, secrets, proxy and Redis infrastructure, workers, and local CLI processes. A local stdio MCP server runs with the launching OS user's authority and has no admin JWT boundary.
- Consumer extensions and config hooks are trusted code with application privileges. Their request-derived data remains untrusted. The `app_factory` of an extra MCP mount is code of this kind: it may be any importable module (it is not limited to `config.allowed_package_prefixes`), and it builds the mount's MCP server, tools, and transport settings. So is `config.ai.server_factory`, which builds the MCP server of the default mount and of the stdio entry point.
- Request bodies, headers, cookies, bearer tokens including their unverified header and claims, MCP JSON-RPC bodies and tool arguments, URLs, upload bytes and metadata, task names and parameters, persisted values derived from callers, Redis job arguments, third-party responses, file paths, and log text may be attacker-controlled.
- Private keys and secrets, the cached key sets of external IdPs, database and Redis connections, filesystem roots, external HTTP destinations, subprocesses, browser workers, and serialized logs are security-sensitive assets and boundaries.

For each deployed application, trace attacker-controlled values through parsing, authorization, queries, file and network operations, task execution, logs, and responses. Confirm which controls fast-domain provides, which requirements belong to the consumer, and which behavior is a dependency contract.

## Security Invariants

### Authentication, authorization, and tenants

- Verify JWT signature with the configured algorithm and expected issuer/audience, expiry, account activity, and the current token-version state. Cookie and Bearer transport must not weaken one another. The role claim in a JWT, when present, is a UI hint; authorization uses current server-side user state.
- Cookie-authenticated unsafe requests require the configured CSRF checks. Forwarded origin or client-IP headers are trusted only when the deployment proxy removes caller-supplied values and supplies its own. Production cookie auth uses HTTPS and secure cookies.
- Registration, Google signup, profile updates, and admin user operations must not permit caller-controlled role escalation. Admin and tenant boundaries are explicit.
- Each auth mount validates its own audience, uses its own cookie names, and performs user lookup in its bound tenant. Any business-record query still needs the record-specific authorization predicate; tenant authentication alone does not add one.
- Login and sign-in resource limits, selected backing store, and proxy-derived client identity must match the deployment's process and network topology.
- Streaming endpoints authenticate and authorize before starting the stream. Long-lived streams do not keep the authentication database session open. Post-start errors must follow the documented stream contract without exposing internal diagnostics.

### MCP mounts and external IdP tokens

- Every HTTP MCP mount, the default one at `config.ai.mount_path` and each entry of `config.ai.mounts`, is registered as an ASGI mount and as a route for the exact path, both behind the same ASGI-level guard. The guard decides before the MCP transport reads the request, and a request it rejects never reaches the mounted app. Enabling AI still requires the startup validation of HTTP authentication.
- A fast-domain token authorizes a mount only through the existing stream authentication path with the admin role. A mount declared with `accept_admin_tokens=False` never takes that path: it accepts external tokens of its own bundle and nothing else.
- An external token is accepted only when all of these hold: the header `alg` is in the bundle's allowlist (RSA signature algorithms only; `none` and HMAC algorithms cannot be configured) and `kid` is a non-empty string, both checked before any key lookup; the key comes from the configured `jwks_url`, never from a location named in the token; the signature verifies; `exp` and `iss` (exact string) are valid; `aud` contains the mount's `resource`; `sub` is in the mount's `allowed_subjects`; and every `required_scopes` entry is granted. No other claim (roles, permissions, email, `azp`) grants or limits anything.
- The unverified `iss` of a bearer token only selects the verification path. A token that names the external issuer is never tried as a fast-domain token, and startup rejects a bundle whose `issuer` equals `config.auth.access_token_issuer`.
- External tokens authenticate MCP mounts only. REST routes reject them, and an accepted external principal is not mapped to a fast-domain user, role, or tenant.
- Mount isolation rests on two checks: the token audience and the mount's own subject allowlist. The audience stops a token from being replayed at another mount. It does not decide who may enter, because an IdP may issue a token for any audience to any of its users; the allowlist does.
- `setup_ai_feature` validates every bundle and the mount list at startup, in every environment, before it mounts anything: `https` URLs (`http` only for a loopback `resource` outside production), a non-empty subject allowlist, unique mount names, mount paths that neither equal nor contain one another (the default mount included), pairwise different `resource` values and metadata routes, and for an extra mount a `resource` path equal to the mount path.
- The protected resource metadata route answers `GET` with a document built from configuration only (`resource`, issuer, bearer method, scopes). It reflects no request data and is registered only for a mount that has a bundle.
- The caller identity handed to a mounted app (`McpPrincipal` in `scope["state"]`) is set per request and only after authentication. A consumer server that uses it must treat a missing principal as unauthenticated. Registry tools receive no caller identity.
- The MCP transport of the default mount, and of the documented factory recipe, runs without Host or Origin validation (the SDK's DNS rebinding protection is off). Authentication is the control there; which host names and paths reach the server is decided by the proxy or forwarder in front of it. A factory that turns the protection on must list the public host names.
- A server built from toolsets (`fast_domain.ai.entry`) serves only the tools and resources that its `Part` list selects, and a tool reads only the connection of its own part. This selects what a mount offers; who may call it is still decided by the guard of that mount alone. The text of an exception reaches the caller only when the toolset lists its type in `shown_errors`, or when a typed tool or a resource raises the SDK's own error type for it; any other exception is answered with a fixed text and written, with its text and traceback, to the `fast_domain.ai.entry` logger. `shown_errors` includes subclasses. The text stays in the log because it is the only trace of the cause; the text of a database exception, for example, can hold row values, so a tool that must keep values out of the log replaces the exception before it raises. The logger does not write the text of an expected error, the values of rejected arguments, or the variables of a resource template that failed in an expected way; the name of an unknown tool or resource is escaped with `repr` and truncated. Tools registered with `@mcp_tool` return the text of every exception to the caller.
- Guard and transport log lines never contain a token, a cookie, a claim of an unverified token, or JSON-RPC `params`. `aud` and `sub` are logged only from a token whose signature verified, escaped with `repr` and truncated. These lines are INFO so that anonymous requests to a public endpoint do not create error-log rows.
- In production, `check_ai_mcp` fails while AI is enabled unless `config.ai.allow_in_production` is set. The flag is one explicit opt-in for the default mount and every extra mount, and it changes the report only, not startup behavior.

### CRUD, files, and assets

- Repository and CRUD helpers preserve authorization predicates supplied by endpoint code. Review object-level access, tenant filters, bulk operations, and related-object reads on each actual path.
- Update schemas and runtime update allowlists restrict writable fields. Response schemas and serializers expose only the intended fields. Pagination, filters, ordering, searches, and body sizes have effective resource limits.
- Asset management mutations are privileged separately from media reads. Public, authenticated, and admin media visibility is enforced for each media route; tenant authentication does not grant admin visibility.
- Upload validation and limits apply while data is read. User-controlled group names and stored paths cannot escape configured storage roots. Cleanup and purge can remove only files owned by the selected records and use safe, authorized target selection.
- Client responses use content URLs rather than internal storage paths where the guide defines that contract.

### Egress, subprocesses, and jobs

- User-controlled outbound URLs follow the documented scheme, host, address, redirect, timeout, and response-size rules. Review DNS resolution at connection time as well as preflight validation.
- Direct and proxy egress are separate paths. In proxy mode, target DNS resolution and connect-time address containment are delegated to the proxy; the worker's preflight address check is advisory. A required proxy fails closed. Ambient proxy variables do not imply coverage for clients with explicit transports.
- Review guarded versus route-only clients and known coverage seams. Consumer-provided fetch callbacks or clients may bypass the guarded builder; assess them individually. Auth doctor JWKS probing follows ambient proxy configuration rather than an auth profile.
- External IdP key sets are fetched from the configured `jwks_url` through the `auth` egress profile and cached per URL. Review the bounds that keep a caller from driving fetches (the unknown-`kid` refresh limit and the failure cooldown) and the stale-on-error window, during which a key the IdP removed can stay trusted while fetches fail. `ai.doctor` is an operator CLI that is not exposed through the invoke API: its IdP requests use the `auth` profile, while its `--base-url` and `--local-url` probes use plain clients, the local one ignoring ambient proxy variables.
- Subprocesses receive explicit arguments and a bounded environment. Do not pass secrets unnecessarily or interpolate request data into shell commands. Check executable option parsing, timeout/termination behavior, and output/response bounds.
- Invoke API exposure is limited to tasks deliberately registered for API execution and privileged API routes require admin auth. Consumer task parameters remain untrusted. CLI and worker execution have different trust boundaries.
- Worker task registration follows resolved packages. Treat Redis job arguments as attacker-influenced if an actor can write to Redis; review task-name dispatch and argument validation. Verify Redis authentication, TLS, and network restrictions from the actual repom configuration and deployment.

### Responses, diagnostics, and logs

- Public exception messages do not contain secrets, internal paths, SQL, raw provider responses, or operator-only diagnostics. Exception handler behavior must be checked in the consuming app: `create_app()` does not automatically register the reusable service-exception handlers.
- `/info`, `/info/fds`, task/error logs, and MCP tools are checked for route protection and data exposure. An ASGI mount needs an ASGI-level guard; FastAPI dependencies on sibling routes do not protect it.
- Secret redaction and agent-safe quarantine are distinct controls. Redaction removes configured secret patterns; quarantine marks raw log content as untrusted instructions/data. Neither control replaces the other.
- Truncated task output redaction is a safety net for credentials emitted accidentally in natural formats. Its boundary tracking covers configured sensitive-key matches up to 256 characters and allows unbounded whitespace around the assignment separator. Output producers can evade pattern-based masking through formatting or encoding choices, so adversarially constructed output is outside this guarantee.

### Configuration, delivery, and dependencies

- Determine effective configuration after dotenv, `CONFIG_HOOK`, environment overrides, and initialization. Startup validation, docs/OpenAPI exposure, CORS, trusted proxy assumptions, public routes, and extension packages are deployment-specific.
- `fast_domain.security_check` supplies the built-in configuration checks listed in `docs/guides/security_check.md`. It has no built-in release or deployment gate; the consumer chooses whether WARN or FAIL blocks its process. Configuration checks do not assess source-code security.
- Installed-environment and full-lock dependency audits identify known advisories in their audited distributions. They do not audit source code, establish that a dependency is safe, or prove the final deployment image matches the lock. Local/Git packages may be skipped; review those source paths separately and audit the final image.
- CI workflows, `.mcp.json`, `.claude/settings.json`, `.codex/config.toml`, and `.pre-commit-config.yaml` are repository/developer configuration outside the wheel package. `src/fast_domain/scripts/` is inside the packaged Python module, and `pyproject.toml` exposes the `e2e` entry point; do not assume these scripts are absent from consumer distributions. They perform network and subprocess work when explicitly run and should be reviewed as tooling.

## Reportability and Severity Context

A reportable candidate has a concrete security property, a plausible path from an actor with stated capabilities to a security impact, and evidence tied to the reviewed revision. Describe the required configuration and privileges, affected data or operation, confidentiality/integrity/availability impact, tenant scope, and blast radius. Distinguish a demonstrated behavior from an unresolved hypothesis and record remaining uncertainty.

Do not suppress a finding because a control is documented, a test exists, the caller is an authenticated user, or a consumer can change configuration. Validate whether the control applies to the actual route and deployment. No finding class is excluded and no accepted risk or severity cap is set. No fixed severity scale has been chosen; the checklist tracks that decision as unresolved instead of inventing one.

## Owner-Confirmed Decisions (2026-10-07)

1. The repository is private and OSS publication is frozen. No external reporting channel is offered. Security reports and findings are tracked only in issuekit for project `fast-domain`. Revisit this arrangement when OSS publication resumes or repository visibility changes.
2. Assessment results, findings, and reproduction details are stored only in issuekit. Repository documents may describe fixes and limitations, but must not contain the title, severity, details, or reproduction steps of an unfixed vulnerability.
3. There are no exclusions or accepted risks. There is no severity cap.
4. Reviews are trigger-based only, as listed in the reusable checklist. There are no scheduled reviews or review automation.
5. This policy is written in English. The reusable checklist is written in natural Japanese. issuekit workflow text remains English ASCII.
6. (2026-10-09) Diagnostic redaction is a safety net for credentials emitted accidentally in natural formats. Truncation-boundary tracking covers sensitive-key matches of at most 256 characters and unbounded whitespace around the separator. Adversarial output formatting or encoding that evades pattern-based masking is out of scope.

## Known Limitations

- The effective router/task/model inventory and reachable exposure vary with consumer hooks, optional extras, manual app assembly, and deployment. The checkout snapshot above cannot stand in for a deployment review.
- Consumer projects own business-record authorization, custom tasks/tools, callback-injected HTTP clients, external proxy policy, app-specific exception registration, and trusted operator access. fast-domain guarantees must not be inferred from a tenant login or a library helper alone.
- External IdP tokens are verified offline. fast-domain does not ask the IdP whether a token or a user was revoked, so a token stays acceptable until `exp` plus 60 seconds of leeway; removing the subject from `allowed_subjects`, which is configuration applied at startup, is the way to end a person's access sooner. Every accepted principal reaches every tool of its mount: fast-domain provides no per-person or per-tool authorization inside a mount, and required scopes are an all-or-nothing condition per mount.
- IdP tenant settings (who may sign in, which audiences a user can obtain, client registration), subject lists, proxy or forwarder rules, and the servers that `app_factory` builds belong to the consumer. Connectivity with a real IdP and a real MCP client is not covered by automated tests, and no extra mount had been connected from a real client when this was written. `ai.doctor` is a diagnostic, not a control: its exposure check proves only the probed paths for an anonymous client.
- The security check runner does not decide deployment policy. Dependency advisory audits do not establish source-code security. Existing guides and tests are evidence entry points, not proof of enforcement.
- FastAPI documentation is live and not pinned to a release. Framework behavior must be reconciled with the locked versions and repository implementation. The bounded pilot assessment is tracked separately; this policy does not perform it.

## Maintenance

Review this policy and the [security review checklist](docs/guides/security/security_review_checklist.md) when authentication, tenant boundaries, exposed routes/tasks/tools, file/network/subprocess paths, public contracts, deployment assumptions, dependencies, CI, agent configuration, or package contents change. Reviews are trigger-based; do not add scheduled automation. Route reporting or risk decisions through the owner-confirmed issuekit process. Do not copy unfixed finding details from issuekit into repository documents.

## References and Baseline

External references were accessed on 2026-10-07. FastAPI's live documentation is behavior context, not a version-specific contract. OWASP ASVS 5.0.0 and OWASP API Security Top 10 2023 are coverage references, not a security certification or severity model.

- [FastAPI OAuth2/JWT tutorial](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)
- [FastAPI OAuth2 scopes](https://fastapi.tiangolo.com/advanced/security/oauth2-scopes/)
- [FastAPI CORS](https://fastapi.tiangolo.com/tutorial/cors/)
- [FastAPI behind a proxy](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)
- [FastAPI security policy](https://github.com/fastapi/fastapi/security/policy) describes upstream FastAPI's policy, not fast-domain's reporting channel.
- [OWASP ASVS](https://owasp.org/projects/asvs), stable version 5.0.0 on the access date. No one-to-one ASVS requirement mapping is claimed here. When a review maps an item, record the versioned requirement ID, for example `v5.0.0-x.y.z`.
- [OWASP API Security Top 10 2023](https://api-security.owasp.org/editions/2023/en/0x10-api-security-risks/) supplies API coverage prompts.

Baseline checked on 2026-10-07 at revision `c292366442dd4274107d8d3fe145cf315b0765dd`. The active uv environment reported FastAPI 0.136.3, Starlette 1.3.1, Pydantic 2.13.4, basekit 0.7.1, fastapi-users 15.0.5, and arq 0.28.0. The repom submodule was at `9b24e388062239d686f6d0e890a72bbb82bd2bf0` (repom package version 0.1.0). Recheck versions against `uv.lock` and the actual environment during each assessment; this baseline does not state that those dependencies were security-audited.

MCP addendum written on 2026-11-22 at revision `fdc6c01f9671cbedc1cd2df59a51a73160932750` (`mcp` 2.3.0 in `uv.lock`). The scope, threat model, invariants, and limitations were extended for external IdP tokens, the protected resource metadata route, and extra MCP mounts, from the [AI guide](docs/guides/ai/README.md) and the implementation. The effective-config snapshot and the dependency baseline above were not re-taken, and the addendum is not an assessment of those features.

On 2026-11-30 the remote MCP client entry of the threat model was extended together with the features it describes: tool result images (revision `2f0e0f772d5d5517f882f329fdee261dc2cf8c68`), server instructions (`9adc2e1ed4764b07d4405a76fca31587a012fda3`), and registered resources and result `_meta` (`c939c4ab1da717c274cee77307fa8237dfb99795`), with `mcp` 2.3.0 in `uv.lock`. The matching checklist item (AI-01) was updated on 2026-12-10. The snapshot and the baseline were not re-taken for these either, and the extension is not an assessment of those features.

On 2026-12-22 the same entry and AI-01 were extended for tool annotations, together with the feature, with `mcp` 2.3.0 in `uv.lock`. The snapshot and the baseline were not re-taken, and the extension is not an assessment of the feature.

On 2026-12-22 the consumer extension entry, the remote MCP client entry, and the MCP invariants were extended for toolsets and `config.ai.server_factory`, together with the feature, with `mcp` 2.3.0 in `uv.lock`. The snapshot and the baseline were not re-taken, and the extension is not an assessment of the feature.
