# Redis Docker 自動化ガイド

**⚠️ Important:** fast-domain は **repom** の Redis 管理機能に完全に依存しています。Docker コンテナの起動・停止・設定はすべて repom が管理します。このドキュメントは、fast-domain 側での Arq 設定と、repom タスクの実行方法を説明しています。

**詳細は [repom Redis Manager Guide](../../submod/repom/docs/guides/redis/redis_manager_guide.md) をご参照ください。**

---

## アーキテクチャ

fast-domain と repom は同じ Redis コンテナを共有します：

```
┌─────────────────────────────────────────┐
│         fast-domain (Arq)               │
│  - Arq タスク実行エンジン                 │
│  - Redis 接続設定（config.arq.*）       │
└─────────────┬───────────────────────────┘
              │ 接続
              ▼
┌─────────────────────────────────────────┐
│           Redis Container               │
│    Port: 6381 (fast_domain_redis)       │
│    Management: repom が管理              │
└█─────────────────────────────────────────┘
              │
┌─────────────┴───────────────────────────┐
│         repom (Database)                │
│  - Redis 接続管理（config.redis.*）      │
│  - Docker コンテナ起動・停止             │
│  - PostgreSQL, pgAdmin も管理           │
└──────────────────────────────────────────┘
```

---

## クイックスタート

### 初回実行時（docker-compose.yml 生成）

repom のタスクで Docker Compose ファイルを生成します：

```bash
# repom の Docker Compose ファイルを生成（初回必須）
poetry run invoke redis.generate
```

このコマンドで以下が生成されます（repom 管理）：
- `data/redis/docker-compose.generated.yml` - Docker Compose 設定
- `data/redis/redis_init/redis.conf` - Redis 設定ファイル

### 2回目以降（起動・停止）

```bash
# Redis を起動（repom タスク経由）
poetry run invoke redis.start

# Redis を停止
poetry run invoke redis.stop

# Redis を完全削除（コンテナ/ボリューム）
poetry run invoke redis.remove
```

---

## fast-domain 側の設定

### Arq 有効化

Arq を有効にするには、[src/fast_domain/config_hook.py](../../src/fast_domain/config_hook.py) で以下を設定します：

```python
def hook_config(config: dataclass) -> dataclass:
    if config.package_name == 'fast_domain':
        # Arq を有効化
        config.arq.enable = True
        
        # Docker 自動起動（オプション）
        config.arq.redis_docker_auto_start = True
        config.arq.redis_docker_start_timeout = 6  # 秒
        
        # Redis 接続設定（repom と共有）
        config.arq.redis_port = 6381  # ⚠️ repom と同じポート必須
    
    # repom 側の設定（Docker コンテナ管理）
    elif config.package_name == 'repom':
        # Redis コンテナ名
        config.redis.container.container_name = "fast_domain_redis"
        # Redis ポート
        config.redis.port = 6381
    
    return config
```

**⚠️ 重要:** `config.arq.redis_port` と `config.redis.port` は **必ず同じ値** に設定してください。

### ポート番号変更

Redis のポート番号を変更する場合は、fast-domain と repom **両方** の設定を変更する必要があります：

```python
# fast-domain 側
config.arq.redis_port = 6380  # 変更例

# repom 側
config.redis.port = 6380  # 同じ値必須
config.redis.container.host_port = 6380
```

---

## API 起動時の自動起動

`poetry run server` 実行時に Redis が自動起動されるようにできます（オプション）。

```python
# config_hook.py
config.arq.redis_docker_auto_start = True
config.arq.redis_docker_start_timeout = 30  # タイムアウト秒数
```

設定時の動作：
- API 起動前に Redis コンテナを自動起動
- 既に起動している場合は、再起動しません
- Docker がない場合は明確なエラーメッセージで起動が失敗

---

## fast-domain-info

Arq と Redis の接続状態を確認できます：

```bash
poetry run fast-domain-info
```

出力例（抜粋）:

```
[Arq Configuration]
  Enable            : True
  Redis Host        : localhost
  Redis Port        : 6381
  Redis Database    : 0
  Timeout           : 10

[Redis Connection Test]
  Status            : ✓ Connected
```

---

## トラブルシューティング

### Port 6381 already allocated

別のサービスが同じポートを使用しています。以下の対応をしてください：

1. **既存 Redis を停止:**
   ```bash
   poetry run invoke redis.stop
   ```

2. **ポート番号を変更:**
   ```python
   # config_hook.py
   config.arq.redis_port = 6382  # fast-domain側
   config.redis.port = 6382      # repom側
   config.redis.container.host_port = 6382
   ```

### Docker not found

Docker Desktop をインストールしてください：
https://www.docker.com/products/docker-desktop

`docker --version` でインストール確認が可能です。

### Redis fails to start

repom のコンテナログを確認してください：

```bash
docker logs fast_domain_redis
```

### docker-compose.generated.yml が見つからない

初回実行時に以下を実行してください：

```bash
poetry run invoke redis.generate
```

これが失敗する場合は、repom のドキュメント [repom Redis Manager Guide](../../submod/repom/docs/guides/redis/redis_manager_guide.md) を確認してください。

---

## 関連コマンド

### repom Redis タスク一覧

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

### さらに詳しい設定

Redis の詳細設定は [repom Config Reference](../../submod/repom/docs/guides/redis/config_reference.md) をご参照ください。

---

## 関連資料

- [repom Redis Manager Guide](../../submod/repom/docs/guides/redis/redis_manager_guide.md) - Redis 管理の詳細
- [Arq Integration Guide](/docs/guides/arq/arq_integration.md) - fast-domain 側の Arq 統合
- [repom Config Reference](../../submod/repom/docs/guides/redis/config_reference.md) - Redis 設定リファレンス
