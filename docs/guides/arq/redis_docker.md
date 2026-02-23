# Redis Docker 自動化ガイド

fast-domain の Arq 統合向けに、Redis を Docker で自動管理します。

**Important:** fast-domain は repom の Redis 管理機能を使用しています。新しい仕様は [repom Redis Manager Guide](../../submod/repom/docs/guides/redis/redis_manager_guide.md) をご参照ください。

---

## クイックスタート

### 初回実行時（docker-compose.yml 生成）

```bash
# Docker Compose ファイルを生成（初回必須）
poetry run invoke redis.generate
```

このコマンドで以下が生成されます：
- `data/redis/docker-compose.generated.yml` - Docker Compose 設定
- `data/redis/redis_init/redis.conf` - Redis 設定ファイル

### 2回目以降（起動・停止）

```bash
# Redis を起動
poetry run invoke redis.start

# Redis を停止
poetry run invoke redis.stop

# Redis を完全削除（コンテナ/ボリューム）
poetry run invoke redis.remove
```

---

## コンテナ名の設定

デフォルトでは `fast_domain_redis` という名前でコンテナが起動します。これは以下で設定されています：

```python
# src/fast_domain/config_hook.py
elif config.package_name == 'repom':
    config.redis.container.container_name = "fast_domain_redis"
```

別の名前にしたい場合は、config_hook.py を修正してください。

---

## API 起動時の自動起動

`poetry run server` の前に Redis を自動起動します。

```python
# src/fast_domain/config_hook.py

def hook_config(config):
    if config.package_name == 'fast_domain':
        config.arq.enable = True
        config.arq.redis_docker_auto_start = True
        config.arq.redis_docker_start_timeout = 30  # タイムアウト秒数
    return config
```

補足:
- 自動起動は uvicorn の起動前に実行されます。
- 既に Redis が起動していれば、再起動しません。
- Docker がない場合は、明確なエラーメッセージで起動が失敗します。

---

## fast-domain-info

Redis の接続状態と設定をまとめて確認できます。

```bash
poetry run fast-domain-info
```

invoke 経由でも実行できます。

```bash
poetry run invoke dev.fast-domain-info
```

出力例（抜粋）:

```
[Arq Configuration]
  Enable            : True
  Redis Host        : localhost
  Redis Port        : 6379
  Redis Database    : 0
  Timeout           : 10

[Redis Connection Test]
  Status            : ✓ Connected
```

---

## トラブルシューティング

### Port 6379 already allocated

別の Redis が起動しています。停止するか、config で別のポート番号に変更してください：

```python
# src/fast_domain/config_hook.py
elif config.package_name == 'repom':
    config.redis.port = 6380  # ポート番号を変更
    config.redis.container.host_port = 6380
```

### Docker not found

Docker Desktop をインストールしてください:
https://www.docker.com/products/docker-desktop

### Redis fails to start

コンテナログを確認してください:

```bash
docker logs fast_domain_redis
```

### docker-compose.generated.yml が見つからない

初回実行時に以下を実行してください:

```bash
poetry run invoke redis.generate
```

---

## 関連コマンド

### すべてのタスクを確認

```bash
poetry run invoke -l | grep redis
```

出力例：
```
  redis.generate         Redis docker-compose.yml を生成（初回実行必須）
  redis.remove           Redis の Docker コンテナを削除
  redis.start            Redis を Docker で起動
  redis.stop             Redis を Docker で停止
```

### 詳細な設定

Redis 設定の詳細は [repom Config Reference](../../submod/repom/docs/guides/redis/config_reference.md) をご参照ください。
