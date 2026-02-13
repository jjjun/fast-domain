# Redis Docker 自動化ガイド

fast-domain の Arq 統合向けに、Redis を Docker で自動管理します。

## クイックスタート

```bash
# Redis を起動
poetry run redis_start

# 状態確認（コンテナ + ping）
poetry run redis_status

# Redis を停止
poetry run redis_stop
```

## API 起動時の自動起動

`poetry run server` の前に Redis を自動起動します。

```python
# config_hook.py

def hook_config(config):
    config.arq.enable = True
    config.arq.redis_docker_auto_start = True
    config.arq.redis_docker_start_timeout = 30
    return config
```

補足:
- 自動起動は uvicorn の起動前に実行されます。
- Docker がない場合は、明確なエラーメッセージで起動が失敗します。

## fast-domain-info

Redis の接続状態と設定をまとめて確認できます。

```bash
poetry run fast-domain-info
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

## トラブルシューティング

### Port 6379 already allocated

別の Redis が起動しています。停止するか、次のファイルでポートを変更してください:

```
src/fast_domain/arq/scripts/redis/docker-compose.yml
```

### Docker not found

Docker Desktop をインストールしてください:
https://www.docker.com/products/docker-desktop

### Redis fails to start

コンテナログを確認してください:

```bash
docker logs fast_domain_redis
```
