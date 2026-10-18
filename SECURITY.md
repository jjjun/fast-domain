# Security Policy

This policy is shared review context for Codex, Claude, and human maintainers. It describes what security reviews should examine; it is not evidence that a control works, a security assessment, or a certification. Review results and finding details follow the reporting rules below.

## System and Scope

fast-domain is a Python framework that consumer projects use to assemble FastAPI applications, CRUD endpoints, authentication, file and asset handling, invoke tasks, Arq workers, diagnostics, and optional MCP tools. Consumer config hooks, extensions, installed extras, and deployment choices affect the reachable surface.

This policy covers fast-domain source, tests, supported project/build configuration, CI and agent configuration when relevant to repository or supply-chain integrity, and fast-domain's use of dependencies. Implementation facts belong in the existing [guides](docs/guides/README.md).

At reviewed revision `c292366442dd4274107d8d3fe145cf315b0765dd` (2026-10-07), the imported effective config resolved router packages `fast_domain.auth.api`, `fast_domain.invoke.api`, `fast_domain.assets.api`, and `fast_domain.info.api`; task packages `fast_domain.auth.tasks`, `fast_domain.tasks`, `fast_domain.invoke.tasks`, `fast_domain.arq.tasks`, `fast_domain.assets.tasks`, and `fast_domain.info.tasks`; model locations `fast_domain.auth`, `fast_domain.invoke`, and `fast_domain.assets`; and Arq definitions `fast_domain.assets.arq.arq_defs`. Auth, tasks, Arq, assets, and info were enabled; AI and errorlog were disabled. `create_app(routers=load_routers())` found nine routers. The app factory also directly included `/files/upload` when auth was enabled and `/`; FastAPI docs routes were enabled. There was no ASGI mount in this observed app. This is a checkout snapshot, not a consumer deployment guarantee. A consumer can pass additional routers and mounts, change configuration, add tenant mounts, and enable optional features. In particular, enabling AI adds a guarded HTTP MCP ASGI mount.

`submod/` (currently `submod/repom`) is a separate repository governed by its own nested `SECURITY.md`. This root policy covers how fast-domain uses that dependency, not the dependency's source. Do not infer a security guarantee for repom or basekit from this policy.

## Threat Model and Trust Boundaries

Reviewers distinguish these actors and boundaries:

- Anonymous HTTP callers can reach only routes actually exposed by the effective app and deployment.
- Authenticated users, tenant users, and default-tenant platform admins have different identities and privileges. A tenant-authenticated user is not automatically authorized for a business record or an admin operation.
- Trusted operators control deployment configuration, secrets, proxy and Redis infrastructure, workers, and local CLI processes. A local stdio MCP server runs with the launching OS user's authority and has no admin JWT boundary.
- Consumer extensions and config hooks are trusted code with application privileges. Their request-derived data remains untrusted.
- Request bodies, headers, cookies, URLs, upload bytes and metadata, task names and parameters, persisted values derived from callers, Redis job arguments, third-party responses, file paths, and log text may be attacker-controlled.
- Private keys and secrets, database and Redis connections, filesystem roots, external HTTP destinations, subprocesses, browser workers, and serialized logs are security-sensitive assets and boundaries.

For each deployed application, trace attacker-controlled values through parsing, authorization, queries, file and network operations, task execution, logs, and responses. Confirm which controls fast-domain provides, which requirements belong to the consumer, and which behavior is a dependency contract.

## Security Invariants

### Authentication, authorization, and tenants

- Verify JWT signature with the configured algorithm and expected issuer/audience, expiry, account activity, and the current token-version state. Cookie and Bearer transport must not weaken one another. The role claim in a JWT, when present, is a UI hint; authorization uses current server-side user state.
- Cookie-authenticated unsafe requests require the configured CSRF checks. Forwarded origin or client-IP headers are trusted only when the deployment proxy removes caller-supplied values and supplies its own. Production cookie auth uses HTTPS and secure cookies.
- Registration, Google signup, profile updates, and admin user operations must not permit caller-controlled role escalation. Admin and tenant boundaries are explicit.
- Each auth mount validates its own audience, uses its own cookie names, and performs user lookup in its bound tenant. Any business-record query still needs the record-specific authorization predicate; tenant authentication alone does not add one.
- Login and sign-in resource limits, selected backing store, and proxy-derived client identity must match the deployment's process and network topology.
- Streaming endpoints authenticate and authorize before starting the stream. Long-lived streams do not keep the authentication database session open. Post-start errors must follow the documented stream contract without exposing internal diagnostics.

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
