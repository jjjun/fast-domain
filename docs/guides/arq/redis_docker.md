# Redis Docker

fast-domain の Arq は repom が管理する Redis Docker 設定を利用します。
Redis コンテナの生成、起動、停止、削除は `repom.redis.*` task を標準入口にします。

## 前提

- Redis container name の標準値は `fast_domain_redis`
- Redis 接続値 (`host` / `port` / `database`) は `repom.config.config.redis` を真実とする
- fast-domain 側の `config.arq.*` は Arq 有効化、worker 設定、Docker auto-start policy を管理する

## 基本操作

ローカル開発や runtime E2E の初回準備では、PostgreSQL / pgAdmin / Redis 起動、
`alembic.ini` 生成、migration、`fast-domain-info` 確認までをまとめて実行できます。

```bash
./scripts/setup_local_runtime.sh
```

この script は既存 DB volume を削除せず、既存 `alembic.ini` も上書きしません。
Redis だけ個別に操作したい場合は以下を使います。

compose 生成:

```bash
uv run invoke repom.redis.generate
```

生成物:

- `data/redis/docker-compose.generated.yml`
- `data/redis/redis_init/redis.conf`

起動:

```bash
uv run invoke repom.redis.start
```

停止:

```bash
uv run invoke repom.redis.stop
```

削除:

```bash
uv run invoke repom.redis.remove
```

## config の考え方

fast-domain 側:

```python
def hook_config(config):
    if config.package_name == "fast_domain":
        config.arq.enable = True
        config.arq.redis_docker_auto_start = True
        config.arq.redis_docker_start_timeout = 6
    return config
```

repom 側:

```python
def hook_config(config):
    if config.package_name == "repom":
        config.redis.container.container_name = "fast_domain_redis"
        config.redis.port = 6381
    return config
```

Arq Redis pool と worker settings は `repom.config.config.redis.host`,
`repom.config.config.redis.port`, `repom.config.config.redis.database` を読みます。
Redis 接続値を変える場合は repom runtime env override または repom config hook で変更します。

## Runtime Env Overrides

Docker auto-start は fast-domain の lifecycle policy なので、Redis 接続 env とは別に
fast-domain env で明示的に制御します。

| Environment variable | Applied config value | Main use |
|---|---|---|
| `FAST_DOMAIN_REDIS_DOCKER_AUTO_START` | `config.arq.redis_docker_auto_start` | Redis Docker bootstrap を有効化または無効化する |
| `FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT` | `config.arq.redis_docker_start_timeout` | Redis readiness timeout 秒数を設定する |

boolean 値は `1` / `true` / `yes` / `on` と `0` / `false` / `no` / `off` を受け付けます。
timeout は 1 以上の整数です。invalid 値は起動時に `ValueError` として扱います。

外部 Redis を使う場合:

```env
REDIS_HOST=redis.example.internal
REDIS_PORT=6379
FAST_DOMAIN_REDIS_DOCKER_AUTO_START=false
```

`REDIS_HOST` が設定されていても、fast-domain は Docker auto-start を自動では無効化しません。
外部 Redis を使う場合は `FAST_DOMAIN_REDIS_DOCKER_AUTO_START=false` を明示してください。

## API 起動時の auto-start

`config.arq.redis_docker_auto_start = True` の場合、app lifecycle 内で Redis 起動を試みます。

```python
config.arq.redis_docker_auto_start = True
config.arq.redis_docker_start_timeout = 6
```

これは `uv run server` や `uvicorn fast_domain:app` のように app lifecycle を通る起動で有効です。

## 確認方法

invoke 一覧:

```bash
uv run invoke --list
```

確認したい task:

- `repom.redis.generate`
- `repom.redis.start`
- `repom.redis.stop`
- `repom.redis.remove`

runtime info:

```bash
uv run fast-domain-info
```

コンテナログ:

```bash
docker logs fast_domain_redis
```

## トラブルシューティング

### Port 6381 already allocated

既存 Redis を停止するか、repom 側の Redis port / container host port を変更します。

```bash
uv run invoke repom.redis.stop
```

port 変更例:

```python
config.redis.port = 6382
config.redis.container.host_port = 6382
```

### compose ファイルがない

まず生成を実行します。

```bash
uv run invoke repom.redis.generate
```

### Docker not found

Docker Desktop を導入し、`docker --version` が通ることを確認します。

## 関連資料

- [Arq Integration](./arq_integration.md)
- `submod/repom/docs/guides/redis/redis_manager_guide.md`
- `submod/repom/docs/guides/redis/README.md`
