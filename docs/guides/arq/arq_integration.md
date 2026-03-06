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

### 3. ワーカーの実装

ワーカーは親プロジェクト側で実装します（fast-domain は関与しない）：

```python
# src/workers/my_worker.py

from arq import cron
from arq.connections import RedisSettings

async def my_task(ctx, data: str):
    """ジョブのタスク関数"""
    print(f"Processing: {data}")
    # 処理を実装...
    return {"success": True, "data": data}


class WorkerSettings:
    """Arq ワーカーの設定"""
    functions = [my_task]
    
    redis_settings = RedisSettings(
        host="localhost",
        port=6379,  # 例: config_hook.py で設定した値と合わせる
        database=0,
    )
    
    max_jobs = 5
    job_timeout = 300
```

ワーカーの起動：

```bash
poetry run arq src.workers.my_worker.WorkerSettings
```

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

詳細は [Testing Guide](/docs/guides/testing_guide.md) をご参照ください。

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
