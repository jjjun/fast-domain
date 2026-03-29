# Redis Docker

`fast-domain` の Arq は `repom` が管理する Redis Docker 設定を利用します。  
Redis コンテナの生成・起動・停止は `repom.redis.*` task を正準とします。

## 前提

- Redis コンテナ名は `fast_domain_redis`
- `fast_domain` 側は `config.arq.*` で接続する
- `repom` 側は `config.redis.*` で Docker と接続情報を管理する
- 両者の port は揃えて扱う

## 基本操作

### compose 生成

```bash
poetry run invoke repom.redis.generate
```

生成物:

- `data/redis/docker-compose.generated.yml`
- `data/redis/redis_init/redis.conf`

### 起動

```bash
poetry run invoke repom.redis.start
```

### 停止

```bash
poetry run invoke repom.redis.stop
```

### 削除

```bash
poetry run invoke repom.redis.remove
```

## config の考え方

`fast_domain` 側:

```python
def hook_config(config):
    if config.package_name == "fast_domain":
        config.arq.enable = True
        config.arq.redis_port = 6381
        config.arq.redis_docker_auto_start = True
        config.arq.redis_docker_start_timeout = 6
    return config
```

`repom` 側:

```python
def hook_config(config):
    if config.package_name == "repom":
        config.redis.container.container_name = "fast_domain_redis"
        config.redis.port = 6381
    return config
```

重要:

- `config.arq.redis_port` と `config.redis.port` は同じ値にする
- port を変えるなら `fast_domain` 側と `repom` 側を同時に直す

## API 起動時の auto start

`config.arq.redis_docker_auto_start = True` の場合、アプリ lifecycle 内で
Redis 起動を試みます。

```python
config.arq.redis_docker_auto_start = True
config.arq.redis_docker_start_timeout = 30
```

これは `poetry run server` や `uvicorn fast_domain:app` のように
app lifecycle を通る起動で有効です。

## 確認方法

### invoke 一覧

```bash
poetry run invoke --list
```

確認したい task:

- `repom.redis.generate`
- `repom.redis.start`
- `repom.redis.stop`
- `repom.redis.remove`

### runtime info

```bash
poetry run fast-domain-info
```

### コンテナログ

```bash
docker logs fast_domain_redis
```

## トラブルシューティング

### Port 6381 already allocated

既存 Redis を止めるか、port を変更します。

```bash
poetry run invoke repom.redis.stop
```

port 変更例:

```python
config.arq.redis_port = 6382
config.redis.port = 6382
config.redis.container.host_port = 6382
```

### compose ファイルがない

まず生成を実行します。

```bash
poetry run invoke repom.redis.generate
```

### Docker not found

Docker Desktop を導入し、`docker --version` が通ることを確認します。

## 関連資料

- [Arq Integration](./arq_integration.md)
- [repom Redis Manager Guide](../../../submod/repom/docs/guides/redis/redis_manager_guide.md)
- [repom Redis Guide](../../../submod/repom/docs/guides/redis/README.md)
