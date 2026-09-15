# Redis Docker

fast-domain uses repom for local Redis Docker operations. fast-domain owns the
Arq lifecycle policy, while repom owns Redis compose generation, Docker
commands, readiness checks, generated config, and password rotation mechanics.

## Defaults

The standard fast-domain local settings are:

- Redis container: `fast_domain_redis`
- Redis host port: `26381`
- Redis database: read from `repom.config.config.redis.database`

Arq Redis pool settings and worker settings read from repom's Redis config.
Change Redis connection values through repom runtime env overrides or a repom
config hook.

## Runtime Env Overrides

Docker auto-start is controlled by fast-domain env values:

| Environment variable | Applied config value | Main use |
|---|---|---|
| `FAST_DOMAIN_REDIS_DOCKER_AUTO_START` | `config.arq.redis_docker_auto_start` | Enable or disable Redis Docker bootstrap |
| `FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT` | `config.arq.redis_docker_start_timeout` | Redis readiness timeout in seconds |

Use `1`, `true`, `yes`, or `on` for true values. Use `0`, `false`, `no`, or
`off` for false values. Timeout values must be integers greater than zero.

When using external Redis, disable the local Docker bootstrap explicitly:

```env
REDIS_HOST=redis.example.internal
REDIS_PORT=6379
FAST_DOMAIN_REDIS_DOCKER_AUTO_START=false
```

Redis password configuration is applied to repom config through:

- `REDIS_PASSWORD`

`REDIS_PASSWORD` is mandatory for `repom.redis.generate`: repom fails closed
and refuses to generate the compose/config files when the password is unset,
empty, or still the literal placeholder `CHANGE_ME` (repom#124).

Updating `REDIS_PASSWORD` updates newly generated files and fresh containers.
It does not rotate a running Redis instance by itself. Use the rotation task
below for an existing running instance.

The FastAPI Arq Redis pool and Arq worker both read
`repom.config.config.redis.password`. After enabling or rotating a Redis
password, restart API and worker processes with the final `REDIS_PASSWORD` so
new connections authenticate to Redis.

## Lifecycle Tasks

Generate compose and config files:

```bash
uv run invoke repom.redis.generate
```

Generated files:

- `data/redis/docker-compose.generated.yml`
- `data/redis/redis_init/redis.conf`

Generation binds the published Redis port to `127.0.0.1` unless
`REDIS_EXPOSE_TO_LAN` is set, and it writes `REDIS_PASSWORD` to a `.env` file
next to the generated compose file with mode `0600`, instead of inlining it
in the compose file.

Start Redis:

```bash
uv run invoke repom.redis.start
```

Stop Redis:

```bash
uv run invoke repom.redis.stop
```

Remove the Redis container:

```bash
uv run invoke repom.redis.remove
```

These lifecycle tasks do not rotate a running Redis password.

## Credential Rotation

fast-domain exposes a thin invoke wrapper over repom's Redis runtime password
rotation helper. The wrapper is CLI-only and is not exposed through the task API
or TaskLog tracking because its arguments can contain passwords.

The rotation task dry-runs by default. Pass `--execute` only after reviewing the
masked command.

Dry-run a password change:

```bash
uv run invoke repom.redis.rotate-password \
  --new-password-stdin \
  --old-password-stdin
```

Execute the password change:

```bash
uv run invoke repom.redis.rotate-password \
  --new-password-stdin \
  --old-password-stdin \
  --execute
```

If Redis currently has no password, omit the old-password option.

`--new-password` and `--old-password` expose values in process arguments;
prefer the `-stdin` options or TTY prompts. When both stdin options are used,
provide the new password first and the old password second.
`--allow-config-password` explicitly permits `config.redis.password` as the
new password.

repom applies `CONFIG SET requirepass` to the running Redis instance and then
regenerates `redis.conf` with the new password so the setting survives restart.
repom passes the old password through `REDISCLI_AUTH` and masks secrets in
output.

## Verification

After Redis rotation:

```bash
docker ps --filter "name=fast_domain_redis"
uv run fast-domain-info
```

Verify authenticated Redis access:

```bash
REDISCLI_AUTH="new-password" redis-cli -p 26381 ping
```

Also verify the application and Arq worker start with the updated env or secret
values. Both processes must see the final `REDIS_PASSWORD`.

## Local Runtime Setup

For a full local runtime setup, use:

```bash
./scripts/setup_local_runtime.sh
```

The setup script prepares PostgreSQL, pgAdmin, Redis, `alembic.ini`,
migrations, and `fast-domain-info`. It does not perform Redis password
rotation.

## Troubleshooting

### Port 26381 Already Allocated

Stop the existing local Redis container or change repom's Redis port and
container host port:

```bash
uv run invoke repom.redis.stop
```

Example config hook override:

```python
config.redis.port = 6382
config.redis.container.host_port = 6382
```

### Compose File Missing

Generate Redis files first:

```bash
uv run invoke repom.redis.generate
```

### Docker Not Found

Start Docker Desktop and confirm:

```bash
docker --version
```
