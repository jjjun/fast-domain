# PostgreSQL / pgAdmin Docker

fast-domain は、開発環境で repom の `db_type` が `postgres` の場合に、
PostgreSQL と pgAdmin の Docker コンテナを API サーバ起動時に自動起動できます。

この機能は fast-domain 側の lifecycle policy です。compose 生成、初期化 SQL、
pgAdmin `servers.json` 生成、Docker 起動は repom の PostgreSQL 管理機構を利用します。

## 設定

fast-domain 側:

```python
def hook_config(config):
    if config.package_name == "fast_domain":
        config.db.postgres_docker_auto_start = True
        config.db.postgres_docker_start_timeout = 30
    return config
```

repom 側:

```python
def hook_config(config):
    if config.package_name == "repom":
        config.db_type = "postgres"
        config.db_name = "fast_domain"
        config.postgres.container.container_name = "fast_domain_postgres"
        config.postgres.container.host_port = 5434
        config.postgres.port = 5434
        config.pgadmin.container.enabled = True
        config.pgadmin.container.container_name = "fast_domain_pgadmin"
        config.pgadmin.container.host_port = 5052
    return config
```

標準の `fast_domain.config_hook:hook_config` では、`EXEC_ENV != "test"` の場合に
`config.db.postgres_docker_auto_start = True` を設定します。
`hook_config_runtime_check` と test 環境では自動起動を無効化します。

## Runtime Env Overrides

Docker auto-start は fast-domain の policy なので、repom の DB 接続 env とは別に
fast-domain env で明示的に制御します。

| Environment variable | Applied config value | Main use |
|---|---|---|
| `FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START` | `config.db.postgres_docker_auto_start` | PostgreSQL / pgAdmin Docker bootstrap を有効化または無効化する |
| `FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT` | `config.db.postgres_docker_start_timeout` | PostgreSQL readiness timeout 秒数を設定する |

boolean 値は `1` / `true` / `yes` / `on` と `0` / `false` / `no` / `off` を受け付けます。
timeout は 1 以上の整数です。invalid 値は起動時に `ValueError` として扱います。

外部 PostgreSQL を使う場合:

```env
REPOM_DATABASE_URL=postgresql+psycopg://user:pass@db.example.internal:5432/app
FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false
```

`REPOM_DATABASE_URL`, `DATABASE_URL`, `POSTGRES_HOST` が設定されていても、
fast-domain は Docker auto-start を自動では無効化しません。外部 DB を使う場合は
`FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false` を明示してください。

## 起動タイミング

`config.db.postgres_docker_auto_start = True` の場合、
`fast_domain.db.bootstrap.postgres_bootstrap_lifespan` が app lifecycle に自動登録されます。

起動順序は次の方針です。

1. repom DB cleanup lifecycle
2. PostgreSQL / pgAdmin Docker bootstrap
3. Redis Docker bootstrap
4. Arq Redis pool lifecycle
5. task registry lifecycle
6. user-defined lifecycle hooks

`uv run server` だけでなく、`uvicorn fast_domain:app` のように app lifecycle を通る起動でも同じ bootstrap 方針が適用されます。

## pgAdmin の扱い

`config.pgadmin.container.enabled = True` の場合、PostgreSQL コンテナだけでなく
pgAdmin コンテナの running 状態も確認します。

PostgreSQL が既に起動済みでも pgAdmin が停止していれば、compose `up -d` を再実行して
pgAdmin を起動対象に含めます。

## 手動操作

ローカル開発や runtime E2E の初回準備では、PostgreSQL / pgAdmin / Redis 起動、
`alembic.ini` 生成、migration、`fast-domain-info` 確認までをまとめて実行できます。

```bash
./scripts/setup_local_runtime.sh
```

この script は既存 DB volume を削除せず、既存 `alembic.ini` も上書きしません。
個別に PostgreSQL だけ操作したい場合は以下を使います。

compose 生成:

```bash
uv run invoke repom.postgres.generate
```

起動:

```bash
uv run invoke repom.postgres.start
```

停止:

```bash
uv run invoke repom.postgres.stop
```

削除:

```bash
uv run invoke repom.postgres.remove
```

## 確認

現在の fast-domain 標準設定:

- PostgreSQL container: `fast_domain_postgres`
- PostgreSQL port: `5434`
- pgAdmin container: `fast_domain_pgadmin`
- pgAdmin port: `5052`
- pgAdmin URL: `http://localhost:5052`

状態確認:

```bash
docker ps --filter "name=fast_domain_postgres"
docker ps --filter "name=fast_domain_pgadmin"
uv run fast-domain-info
```

## 注意

- 本番環境や外部 PostgreSQL を使う環境では `FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false` を設定してください。
- Docker / docker-compose がない環境で auto-start が有効な場合、サーバ起動時に `RuntimeError` として失敗理由を報告します。
- readiness wait は PostgreSQL の `pg_isready` ベースです。pgAdmin の HTTP UI readiness までは待ちません。
