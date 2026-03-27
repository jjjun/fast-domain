# Arq Redis Pool 統合ガイド

fast-domain での Arq (Redis-based job queue) の使い方

## 概要

fast-domain は Arq Redis Pool の自動ライフサイクル管理を提供します。config で有効化するだけで、FastAPI 起動時に Redis Pool が自動的に初期化され、終了時にクローズされます。

### 主な機能

- ✅ **自動ライフサイクル管理**: FastAPI 起動/終了時に Redis Pool を管理
- ✅ **Config ベース**: `config.arq.enable = True` で有効化
- ✅ **シンプルな API**: `get_redis_pool()` で Redis Pool を取得
- ✅ **オプショナル**: arq を使わないプロジェクトには影響なし
- ✅ **Docker 自動化**: Redis の起動/停止と自動起動（オプション）

Redis の Docker 管理は別ガイドにまとめています:
- [Redis Docker Automation Guide](./redis_docker.md)

## インストール

### 1. arq パッケージのインストール

```bash
pip install fast-domain[arq]
# または
poetry add arq
```

### 2. fakeredis のインストール（テスト用）

```bash
poetry add --group dev fakeredis
```

## 基本的な使い方

### 1. Config で有効化

`config_hook.py` で Arq を有効化：

```python
# config_hook.py

def hook_config(config):
    if config.package_name == 'fast_domain':
        config.arq.enable = True
        config.arq.redis_port = 6381  # repom と共有
        config.arq.worker_module = "fast_domain.assets.tasks.arq_worker.WorkerSettings"
        config.arq.cron_enabled = False  # 初期値。worker 起動時に切替可

    return config
```

これだけで、FastAPI 起動時に Redis Pool が自動的に初期化されます。

### 2. ルートでジョブをエンキュー

```python
# src/routes/jobs.py

from fastapi import APIRouter
from fast_domain.arq import get_redis_pool
from pydantic import BaseModel

router = APIRouter(prefix="/jobs", tags=["Jobs"])


class JobRequest(BaseModel):
    data: str


@router.post("/enqueue")
async def enqueue_job(request: JobRequest):
    """ジョブを Arq キューに投入"""
    redis = await get_redis_pool()
    
    # ジョブをエンキュー
    job = await redis.enqueue_job(
        "my_task",  # タスク名
        data=request.data,
    )
    
    return {
        "job_id": job.job_id,
        "status": "enqueued"
    }


@router.get("/status/{job_id}")
async def get_job_status(job_id: str):
    """ジョブの状態を取得"""
    redis = await get_redis_pool()
    
    # ジョブの結果を取得
    result = await redis.job_result(job_id)
    
    return {
        "job_id": job_id,
        "result": result
    }
```

### 3. ワーカーの実装と起動

assets verification では、標準 worker 実装として `fast_domain.assets.tasks.arq_worker.WorkerSettings` を利用できます。

起動方法は 2 系統あります。

1. 正準コマンド（Arq CLI）

```bash
poetry run arq fast_domain.assets.tasks.arq_worker.WorkerSettings
```

2. fast-domain の統一導線（invoke タスク）

```bash
# config の worker_module を使用（既定で cron 有効）
poetry run invoke tasks.worker-start

# cron 無効で起動（緊急退避用）
poetry run invoke tasks.worker-start-no-cron
```

`tasks.worker-start*` は内部で Arq CLI を実行します。
invoke タスクの実装本体は `src/fast_domain/arq/tasks/tasks.py` にあり、`src/fast_domain/arq/tasks/__init__.py` を入口にして `assets.tasks` と同じ構成に揃えています。`fast_domain.tasks.arq` は task discovery 互換の入口として残しています。

## Config 設定項目

### ArqConfig

| 設定項目 | 型 | デフォルト | 説明 |
|---------|------|-----------|------|
| `enable` | `bool` | `False` | Arq 機能を有効化 |
| `redis_host` | `str` | `"localhost"` | Redis サーバーのホスト |
| `redis_port` | `int` | `6379` | Redis サーバーのポート（config_hook.py で上書き可） |
| `redis_database` | `int` | `0` | Redis データベース番号 |
| `pool_min_size` | `int \| None` | `None` | 最小接続プール数（オプション） |
| `pool_max_size` | `int \| None` | `None` | 最大接続プール数（オプション） |
| `timeout` | `int` | `10` | 接続タイムアウト（秒） |
| `redis_docker_auto_start` | `bool` | `False` | Redis を Docker で自動起動 |
| `redis_docker_start_timeout` | `int` | `30` | Redis 起動待機タイムアウト（秒） |
| `worker_module` | `str` | `"fast_domain.assets.tasks.arq_worker.WorkerSettings"` | worker 起動時に使用する WorkerSettings パス |
| `cron_enabled` | `bool` | `False` | worker の `cron_jobs` を有効化するか |

### 設定例

```python
# config_hook.py

def hook_config(config):
    if config.package_name == 'fast_domain':
        config.arq.enable = True
        config.arq.redis_port = 6381  # repom と同じポート
        
        # オプション
        config.arq.pool_min_size = 1
        config.arq.pool_max_size = 10
        config.arq.timeout = 30
        config.arq.worker_module = "fast_domain.assets.tasks.arq_worker.WorkerSettings"
        config.arq.cron_enabled = False
    
    return config
```

## 動作の仕組み

### 1. ライフサイクル自動登録

`config.arq.enable = True` の場合、`arq_lifespan` が自動的に登録されます：

```python
# fast_domain/__init__.py (内部処理)

def load_lifecycle_hooks():
    lifecycle_funcs = []
    
    # 1. repom lifecycle (auto)
    lifecycle_funcs.extend(_auto_register_repom_lifecycle())
    
    # 2. arq lifecycle (auto) ← 自動登録
    if config.arq.enable:
        from fast_domain.arq.lifespan import arq_lifespan
        lifecycle_funcs.append(arq_lifespan)
    
    # 3. user-defined hooks
    for hook in config.lifecycle_hooks:
        # ...
    
    return _combine_lifecycle_hooks(lifecycle_funcs)
```

### 2. 起動時処理

FastAPI 起動時に以下が実行されます：

```
1. Redis Pool を作成
2. Redis に ping して接続確認
3. ログ出力: "✅ Arq Redis Pool initialized successfully"
```

### 3. 終了時処理

FastAPI 終了時に以下が実行されます：

```
1. Redis Pool をクローズ
2. ログ出力: "✅ Arq Redis Pool closed successfully"
```

## Worker 運用メモ

### 常駐プロセスとしての基本方針

- 実行本体は `poetry run arq <worker_module>`
- オペレーション導線は `poetry run invoke tasks.worker-start*`
- invoke タスク実装は `src/fast_domain/arq/tasks/tasks.py` に配置し、`src/fast_domain/arq/tasks/__init__.py` を入口にして既存 discovery のため `fast_domain.tasks.arq` から再公開する
- `tasks.worker-start` は既定で `cron_enabled=true` を設定する
- `tasks.worker-start-no-cron` は cron を止めたいときの退避用導線として残す
- `cron_enabled` は環境別に切り替える（local/CI は `false`、production は `true` 推奨）

### 再起動・監視

- Docker 運用時: `restart: unless-stopped` 等のポリシーを設定
- プロセス監視: worker の標準出力ログを収集し、例外頻度を監視
- 失敗再試行: `verify_failed_assets_job` が毎時実行されるため、継続失敗件数を監視対象にする

## テスト

### Unit Tests（Mock 使用）

テスト環境では `config.arq.enable = False` に設定されるため、get_redis_pool() の呼び出しをテストする場合は Mock を使用します：

```python
# tests/unit_tests/test_my_routes.py

import pytest
from unittest.mock import AsyncMock, patch

@pytest.mark.asyncio
async def test_enqueue_job():
    """ジョブをエンキューできることを確認"""
    mock_pool = AsyncMock()
    mock_job = AsyncMock()
    mock_job.job_id = "test-job-id"
    mock_pool.enqueue_job = AsyncMock(return_value=mock_job)
    
    with patch("fast_domain.arq.get_redis_pool", return_value=mock_pool):
        from src.routes.jobs import enqueue_job, JobRequest
        result = await enqueue_job(JobRequest(data="test"))
        
        assert result["job_id"] == "test-job-id"
        assert result["status"] == "enqueued"
```

詳細は [Testing Guide](../testing/README.md) をご参照ください。

## よくある質問

### Q1: ジョブデータは DB に入る？

**A**: いいえ。Arq は Redis のみを使用します。

- **Redis**: ジョブキュー、実行状態、結果（TTL）
- **DB（オプション）**: 履歴、監査ログ（親プロジェクトの責任）

### Q2: 複数のワーカーを起動できる？

**A**: はい。Arq ワーカーは複数起動可能です：

```bash
poetry run arq src.workers.worker1.WorkerSettings
poetry run arq src.workers.worker2.WorkerSettings
```

### Q3: arq がインストールされていない場合は？

**A**: ImportError が発生します。`pip install fast-domain[arq]` でインストールしてください。

### Q4: Redis の接続が失敗したら？

**A**: FastAPI の起動が中断されます。

ログ例：
```
❌ Failed to initialize Arq Redis Pool: [Errno 111] Connection refused
```

## まとめ

1. ✅ `pip install fast-domain[arq]` でインストール
2. ✅ `config.arq.enable = True` で有効化
3. ✅ `get_redis_pool()` で Redis Pool を取得
4. ✅ ワーカーは親プロジェクトで実装
5. ✅ テストは fakeredis で簡単

fast-domain が Redis Pool のライフサイクルを自動管理するので、アプリケーションコードに集中できます。

## 参考資料

- [Arq Documentation](https://arq-docs.helpmanual.io/)
- [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/)
- [fakeredis Documentation](https://fakeredis.readthedocs.io/)
