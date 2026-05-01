# PostgreSQL / pgAdmin Docker

fast-domain は、開発環境で repom の `db_type` が `postgres` の場合に、
PostgreSQL と pgAdmin の Docker コンテナを API サーバ起動時に自動起動できます。

この機能は fast-domain 側の runtime policy です。compose 生成、初期化 SQL、
pgAdmin `servers.json` 生成、Docker 起動は repom の PostgreSQL 管理機構を再利用します。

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

## 起動タイミング

`config.db.postgres_docker_auto_start = True` の場合、
`fast_domain.db.bootstrap.postgres_bootstrap_lifespan` が app lifecycle に自動登録されます。

起動順は次の方針です。

1. repom DB cleanup lifecycle
2. PostgreSQL / pgAdmin Docker bootstrap
3. Redis Docker bootstrap
4. Arq Redis pool lifecycle
5. task registry lifecycle
6. user-defined lifecycle hooks

`poetry run server` だけでなく、`uvicorn fast_domain:app` のように app lifecycle を通る起動でも
同じ bootstrap 方針が適用されます。

## pgAdmin の扱い

`config.pgadmin.container.enabled = True` の場合、PostgreSQL コンテナだけでなく
pgAdmin コンテナの running 状態も確認します。

PostgreSQL が既に起動済みでも pgAdmin が停止していれば、compose `up -d` を再実行して
pgAdmin を起動対象に含めます。

## 手動操作

compose 生成:

```bash
poetry run invoke repom.postgres.generate
```

起動:

```bash
poetry run invoke repom.postgres.start
```

停止:

```bash
poetry run invoke repom.postgres.stop
```

削除:

```bash
poetry run invoke repom.postgres.remove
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
poetry run fast-domain-info
```

## 注意

- 本番や外部 PostgreSQL を使う環境では、`config.db.postgres_docker_auto_start = False` にしてください。
- Docker / docker-compose がない環境ではサーバ起動時に `RuntimeError` として失敗理由を報告します。
- readiness wait は PostgreSQL の `pg_isready` ベースです。pgAdmin の HTTP UI readiness までは待ちません。
