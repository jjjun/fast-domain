# PostgreSQL And pgAdmin Docker

fast-domain uses repom for local PostgreSQL and pgAdmin Docker operations.
fast-domain owns the application lifecycle policy, while repom owns compose
generation, Docker commands, readiness checks, and credential rotation
mechanics.

## Defaults

The standard fast-domain local settings are:

- PostgreSQL container: `fast_domain_postgres`
- PostgreSQL host port: `25434`
- pgAdmin container: `fast_domain_pgadmin`
- pgAdmin host port: `25052`
- pgAdmin URL: `http://localhost:25052`
- PostgreSQL databases: `fast_domain`, `fast_domain_dev`,
  `fast_domain_test`

fast-domain enables PostgreSQL Docker auto-start outside test execution through
`fast_domain.config_hook:hook_config`.

## Runtime Env Overrides

Docker auto-start is controlled by fast-domain env values:

| Environment variable | Applied config value | Main use |
|---|---|---|
| `FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START` | `config.db.postgres_docker_auto_start` | Enable or disable PostgreSQL and pgAdmin bootstrap |
| `FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT` | `config.db.postgres_docker_start_timeout` | PostgreSQL readiness timeout in seconds |

Use `1`, `true`, `yes`, or `on` for true values. Use `0`, `false`, `no`, or
`off` for false values. Timeout values must be integers greater than zero.

When using external PostgreSQL, disable the local Docker bootstrap explicitly:

```env
REPOM_DATABASE_URL=postgresql+psycopg://user:pass@db.example.internal:5432/app
FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false
```

PostgreSQL and pgAdmin credentials are applied to repom config through repom's
env override helpers:

- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `PGADMIN_DEFAULT_EMAIL`
- `PGADMIN_DEFAULT_PASSWORD`

`POSTGRES_PASSWORD` is mandatory for `repom.postgres.generate` / `repom.postgres.start`,
and `PGADMIN_DEFAULT_PASSWORD` is mandatory whenever the pgAdmin container is
enabled: repom fails closed and refuses to generate or start the service when
the password is unset, empty, or still the literal placeholder `CHANGE_ME`
(repom#124).

Updating these env values updates newly generated files and fresh volumes. It
does not rotate credentials inside already initialized PostgreSQL or pgAdmin
volumes. Use the rotation tasks below for existing volumes.

## Lifecycle Tasks

Generate compose files:

```bash
uv run invoke repom.postgres.generate
```

Generation binds the published PostgreSQL and pgAdmin ports to `127.0.0.1`
unless `POSTGRES_EXPOSE_TO_LAN` / `PGADMIN_EXPOSE_TO_LAN` is set, and it writes
`POSTGRES_PASSWORD` (and `PGADMIN_DEFAULT_PASSWORD` when pgAdmin is enabled)
to a `.env` file next to the generated compose file with mode `0600`, instead
of inlining them in the compose file.

Auto-start reuses the existing compose file and `.env` when both exist; it
generates the files when either is missing. Generation refuses to replace an
existing `.env` when its secrets differ from the current config. Add
`--force-regenerate` to `repom.postgres.generate` or `repom.postgres.start` to
intentionally replace those secrets. When `.env` content changes, its previous
content is kept in `.env.bak` with mode `0600` (one prior generation).

When auto-start reuses an existing `.env`, it refuses to start, and application
startup fails, if `POSTGRES_PASSWORD` (or `PGADMIN_DEFAULT_PASSWORD` while
pgAdmin is enabled) is set in the process environment to a value other than the
one stored in `.env`. This includes values that `load_dotenv()` read from the
project `.env`, and an empty value counts as set, because Docker Compose
resolves `${VAR}` from the process environment before the compose-directory
`.env`. The error message names the variable and never its value; it also names
repom console scripts (`postgres_rotate_credentials`,
`pgadmin_rotate_password`, `postgres_generate`). To fix it, unset the variable,
set it equal to the stored value, rotate with
`repom.postgres.rotate-credentials` or `repom.pgadmin.rotate-password`, or
replace the stored secrets with `repom.postgres.start --force-regenerate`
(which does not change the password inside an already initialized volume). When
the variable is unset or equals the stored value, the stored `.env` is the
effective source of the secret. The policy is in repom (repom#294; see
`submod/repom/SECURITY.md`, "Administrative operations and files").

Explicit `repom.postgres.start` compares the configured credentials with the
stored `.env`, not the process environment. With the default env overrides the
configured password is the exported value, so a mismatch fails closed as
described above. A `CONFIG_HOOK` that sets the password without reading
`POSTGRES_PASSWORD` (or `PGADMIN_DEFAULT_PASSWORD`) can still let a stale export
take precedence over the value in `.env` on that path. Unset it when starting
with the password stored in `.env`.

Start containers:

```bash
uv run invoke repom.postgres.start
```

Stop containers:

```bash
uv run invoke repom.postgres.stop
```

Remove containers and data volumes:

> **Warning:** This command deletes PostgreSQL and pgAdmin data stored in named
> volumes. Use `repom.postgres.stop` to stop the containers while keeping their
> data.

```bash
uv run invoke repom.postgres.remove
```

These lifecycle tasks do not rotate existing credentials.

## Credential Rotation

fast-domain exposes thin invoke wrappers over repom's data-preserving
credential rotation helpers. The wrappers are CLI-only and are not exposed
through the task API or TaskLog tracking because their arguments can contain
passwords.

All rotation tasks dry-run by default. Pass `--execute` only after reviewing the
masked plan.

### PostgreSQL Password Rotation

Dry-run a password-only rotation for the configured PostgreSQL role:

```bash
uv run invoke repom.postgres.rotate-credentials --new-password-stdin
```

Execute the reviewed plan:

```bash
uv run invoke repom.postgres.rotate-credentials \
  --new-password-stdin \
  --execute
```

The task delegates to `repom.postgres.credentials.rotate_postgres_credentials`.
After a successful `--execute`, repom updates the compose-dir `.env` with the
new password and keeps the previous content in `.env.bak`. Dry-runs and failed
rotations leave `.env` unchanged.
The current password reaches `psql` inside the container as `PGPASSWORD` in a
short-lived, owner-only (`0600`) temporary file passed with `docker exec
--env-file`; it never appears in process arguments or the host process
environment. `psql` output is captured, and a failing step raises
`PostgresCredentialRotationError` with both the current and new password
masked. Dry-run output shows the placeholder `<postgres-auth-env-file>` in
place of that file when a current password is set.
`--new-password` and `--current-password` expose values in process arguments;
prefer the `-stdin` options or TTY prompts. `--new-password-stdin` reads the new
password first, followed by `--current-password-stdin` when both are used.
`--allow-config-password` explicitly permits `config.postgres.password` as the
new password.

### PostgreSQL Replacement Role

Use the replacement-role path when moving from a weak default role to an
application-specific role:

```bash
uv run invoke repom.postgres.rotate-credentials \
  --current-user repom \
  --current-password-stdin \
  --new-user fast_domain_app \
  --new-password-stdin \
  --databases "fast_domain,fast_domain_dev,fast_domain_test" \
  --execute
```

The replacement-role path grants access to the configured databases, schemas,
tables, sequences, and future default privileges. It does not drop the old role
automatically.

Use `--schemas "public,other_schema"` when grants are needed outside `public`.

### pgAdmin Password Rotation

Dry-run the pgAdmin administrator password update:

```bash
uv run invoke repom.pgadmin.rotate-password --new-password-stdin
```

Execute the update:

```bash
uv run invoke repom.pgadmin.rotate-password \
  --new-password-stdin \
  --execute
```

`--new-password` exposes the value in process arguments; prefer
`--new-password-stdin` or the TTY prompt. `--allow-config-password` explicitly
permits `config.pgadmin.password` as the new password.

After a successful `--execute`, repom updates the compose-dir `.env` with the
new password and keeps the previous content in `.env.bak`. Confirmed volume
recreation does the same; dry-runs and failed operations leave `.env` unchanged.

If the pgAdmin image cannot update the existing user, regenerate compose with
the new pgAdmin env values and recreate only the pgAdmin volume:

```bash
uv run invoke repom.pgadmin.rotate-password --recreate-volume
uv run invoke repom.pgadmin.rotate-password \
  --recreate-volume \
  --execute \
  --confirm-recreate-volume
uv run invoke repom.postgres.start
```

This fallback removes pgAdmin UI state only. It does not remove PostgreSQL data
or the PostgreSQL Docker volume.

## Verification

After PostgreSQL or pgAdmin rotation:

```bash
docker ps --filter "name=fast_domain_postgres"
docker ps --filter "name=fast_domain_pgadmin"
uv run fast-domain-info
```

Also verify:

- PostgreSQL login succeeds with the final application role and password.
- pgAdmin login succeeds with the new administrator password.
- The application starts with the updated env or secret values.

## Local Runtime Setup

For a full local runtime setup, use:

```bash
./scripts/setup_local_runtime.sh
```

The setup script prepares PostgreSQL, pgAdmin, Redis, `alembic.ini`,
migrations, and `fast-domain-info`. It does not delete existing PostgreSQL
volumes and it does not perform credential rotation.
