# Issue #007: Arq Redis Pool 統合機能の追加

**作成日**: 2025-12-27  
**完了日**: 2025-12-27  
**状態**: Completed  
**優先度**: Medium  
**担当**: AI Agent

## 概要

fast-domain に Arq Redis Pool のライフサイクル管理機能を追加します。auth 機能と同様に、オプション機能として config で有効化できるようにします。

## 背景

- mine-py プロジェクトで Arq (Redis ベースのジョブキュー) を使用している
- 現在は mine-py 側で arq_lifespan を個別に実装している
- fast-domain 側で統合することで、複数プロジェクトで再利用可能になる
- auth 機能と同様の設計パターンで実装する

## 参考実装（mine-py）

### 既存の実装構造

```
mine-py/src/workers/
├── arq_lifespan.py          # FastAPI lifespan フック
├── arq_helper.py            # Redis Pool 管理、ジョブエンキュー
└── voice_generation_worker.py  # Arq ワーカー設定
```

### 主要機能

1. **arq_lifespan.py**: FastAPI lifespan で Redis Pool を初期化・クローズ
2. **arq_helper.py**: 
   - グローバル Redis Pool 管理 (`_redis_pool`)
   - `get_redis_pool()`: Pool 取得（未初期化なら作成）
   - `close_redis_pool()`: Pool クローズ
   - `enqueue_voice_generation_job()`: ジョブエンキュー
3. **WorkerSettings**: Redis 接続設定（host, port, database）

## 目標

fast-domain に Arq 統合機能を追加し、以下を実現する：

1. ✅ **Config での有効化**: `config.arq.enable = True` でオプション有効化
2. ✅ **Redis 接続設定**: host, port, database などを config で管理
3. ✅ **Lifespan 自動登録**: enable=True の場合、自動的に lifecycle_hooks に登録
4. ✅ **Redis Pool 管理**: シングルトンパターンで Pool を管理
5. ✅ **テスト完備**: Unit Tests & Integration Tests
6. ✅ **ドキュメント**: 使い方ガイドを作成

## 設計

### 1. ディレクトリ構造

auth 機能と同様の構造で実装：

```
src/fast_domain/
├── arq/
│   ├── __init__.py          # 公開API
│   ├── lifespan.py          # FastAPI lifespan フック
│   ├── dependencies.py      # Redis Pool 管理（arq_helper 相当）
│   └── config.py            # ArqConfig（必要に応じて）
```

### 2. Config 設計

```python
# src/fast_domain/config.py

@dataclass
class ArqConfig:
    """Arq Redis Pool 設定
    
    Attributes:
        enable: Arq 機能を有効化
        redis_host: Redis サーバーのホスト
        redis_port: Redis サーバーのポート
        redis_database: Redis データベース番号
        pool_min_size: 最小接続プール数（オプション）
        pool_max_size: 最大接続プール数（オプション）
        timeout: 接続タイムアウト（秒）
    """
    enable: bool = field(default=False)
    redis_host: str = field(default="localhost")
    redis_port: int = field(default=6379)
    redis_database: int = field(default=0)
    pool_min_size: int | None = field(default=None)
    pool_max_size: int | None = field(default=None)
    timeout: int = field(default=10)

@dataclass
class FastDomainConfig(Config):
    # ...既存の設定
    auth: AuthConfig = field(default_factory=AuthConfig)
    arq: ArqConfig = field(default_factory=ArqConfig)  # ← 追加
```

### 3. Lifespan 実装

```python
# src/fast_domain/arq/lifespan.py

from contextlib import asynccontextmanager
from fastapi import FastAPI
import logging

logger = logging.getLogger(__name__)

@asynccontextmanager
async def arq_lifespan(app: FastAPI):
    """Arq Redis Pool のライフサイクル管理
    
    起動時:
        - Redis Pool を初期化
        - 接続確認（ping）
    終了時:
        - Pool をクローズ
    """
    from fast_domain.arq.dependencies import get_redis_pool, close_redis_pool
    
    # 起動時処理
    logger.info("🚀 Initializing Arq Redis Pool...")
    try:
        pool = await get_redis_pool()
        await pool.ping()
        logger.info("✅ Arq Redis Pool initialized successfully")
    except Exception as e:
        logger.error(f"❌ Failed to initialize Arq Redis Pool: {e}")
        raise
    
    yield
    
    # 終了時処理
    logger.info("🔄 Closing Arq Redis Pool...")
    try:
        await close_redis_pool()
        logger.info("✅ Arq Redis Pool closed successfully")
    except Exception as e:
        logger.error(f"❌ Failed to close Arq Redis Pool: {e}")
```

### 4. Dependencies 実装

```python
# src/fast_domain/arq/dependencies.py

from typing import Optional
from arq import create_pool, ArqRedis
from arq.connections import RedisSettings
from fast_domain.config import config

# グローバルな Redis プールインスタンス
_redis_pool: Optional[ArqRedis] = None

async def get_redis_pool() -> ArqRedis:
    """Redis プールを取得
    
    Returns:
        ArqRedis: Redis 接続プール
    """
    global _redis_pool
    
    if _redis_pool is None:
        redis_settings = RedisSettings(
            host=config.arq.redis_host,
            port=config.arq.redis_port,
            database=config.arq.redis_database,
        )
        _redis_pool = await create_pool(redis_settings)
    
    return _redis_pool

async def close_redis_pool():
    """Redis プールを閉じる"""
    global _redis_pool
    
    if _redis_pool is not None:
        await _redis_pool.close()
        _redis_pool = None
```

### 5. Lifecycle 自動登録

```python
# src/fast_domain/__init__.py

def load_lifecycle_hooks() -> Callable | None:
    """Load and combine lifecycle hooks from configured lifecycle_hooks.
    
    Automatically includes:
        - repom.database:get_lifespan_manager (if repom is installed)
        - fast_domain.arq:arq_lifespan (if config.arq.enable=True)  # ← 追加
        - User-defined hooks from config.lifecycle_hooks
    """
    from fast_domain.config import config
    
    lifecycle_funcs = []
    
    # 1. Auto-register repom lifecycle (if available)
    lifecycle_funcs.extend(_auto_register_repom_lifecycle())
    
    # 2. Auto-register arq lifecycle (if enabled)  # ← 追加
    if config.arq.enable:
        try:
            from fast_domain.arq.lifespan import arq_lifespan
            lifecycle_funcs.append(arq_lifespan)
            logger.info("✅ Auto-registered arq lifecycle: arq_lifespan")
        except ImportError as e:
            logger.error(f"Failed to load arq_lifespan: {e}")
            raise
    
    # 3. Load user-defined lifecycle hooks
    for hook in config.lifecycle_hooks:
        # ...既存の処理
```

### 6. 公開 API

```python
# src/fast_domain/arq/__init__.py

"""Arq Redis Pool integration for fast-domain.

Usage:
    # config_hook.py
    def hook_config(config):
        config.arq.enable = True
        config.arq.redis_host = "localhost"
        config.arq.redis_port = 6379
        return config
    
    # routes/jobs.py
    from fast_domain.arq import get_redis_pool
    
    @router.post("/jobs/enqueue")
    async def enqueue_job(job_data: JobData):
        redis = await get_redis_pool()
        job = await redis.enqueue_job("my_task", data=job_data)
        return {"job_id": job.job_id}
"""

from fast_domain.arq.dependencies import get_redis_pool, close_redis_pool
from fast_domain.arq.lifespan import arq_lifespan

__all__ = [
    "get_redis_pool",
    "close_redis_pool",
    "arq_lifespan",
]
```

## 実装ステップ

### Phase 1: 基本実装

- [ ] **Step 1**: `ArqConfig` を `config.py` に追加
- [ ] **Step 2**: `src/fast_domain/arq/` ディレクトリ作成
- [ ] **Step 3**: `arq/dependencies.py` 実装
- [ ] **Step 4**: `arq/lifespan.py` 実装
- [ ] **Step 5**: `arq/__init__.py` 公開API実装
- [ ] **Step 6**: `__init__.py` に自動登録ロジック追加

### Phase 2: テスト実装

- [ ] **Step 7**: Unit Tests 作成
  - `tests/unit_tests/arq/test_dependencies.py`
  - `tests/unit_tests/arq/test_lifespan.py`
  - Mock を使用して Redis 接続をシミュレート
- [ ] **Step 8**: Integration Tests 作成
  - `tests/integration_tests/test_arq_integration.py`
  - 実際の Redis（または fakeredis）を使用
  - Lifespan の動作確認

### Phase 3: ドキュメント

- [ ] **Step 9**: 使い方ガイド作成
    - `docs/guides/arq/arq_integration.md`
  - Config 設定方法
  - 基本的な使い方
  - mine-py からの移行ガイド
- [ ] **Step 10**: README.md 更新
  - Arq 機能の説明を追加
  - 依存パッケージ（arq）の記載

## 技術的考慮事項

### 1. 依存パッケージ

- **arq**: オプショナル依存として追加
- pyproject.toml の extras に追加: `pip install fast-domain[arq]`

```toml
[tool.poetry.dependencies]
arq = { version = "^0.26", optional = true }

[tool.poetry.extras]
arq = ["arq"]
```

### 2. エラーハンドリング

- arq がインストールされていない場合のエラーメッセージ
- Redis 接続失敗時の適切なログとエラー
- enable=True だが arq がない場合は ImportError

### 3. テスト戦略

**Unit Tests**:
- Mock を使用して Redis 接続をシミュレート
- `unittest.mock.AsyncMock` で ArqRedis をモック
- Lifespan の起動・終了処理を確認

**Integration Tests**:
- `fakeredis[aioredis]` を使用（または実際の Redis）
- Lifespan の実際の動作を確認
- Pool の初期化・クローズを検証

### 4. Auth との一貫性

auth 機能と同じパターンで実装：
- ✅ Config での有効化フラグ
- ✅ 専用ディレクトリ（`arq/`）
- ✅ 自動登録ロジック（`load_lifecycle_hooks()`）
- ✅ 公開 API（`__init__.py`）
- ✅ テスト完備

## 成功基準

1. ✅ `config.arq.enable = True` で Arq 機能が有効化される
2. ✅ FastAPI 起動時に Redis Pool が自動初期化される
3. ✅ FastAPI 終了時に Redis Pool が自動クローズされる
4. ✅ `get_redis_pool()` で Redis Pool を取得できる
5. ✅ Unit Tests が成功する（カバレッジ 80% 以上）
6. ✅ Integration Tests が成功する
7. ✅ ドキュメントが整備されている
8. ✅ mine-py から fast-domain の実装に移行できる

## 影響範囲

### 新規ファイル

- `src/fast_domain/arq/__init__.py`
- `src/fast_domain/arq/lifespan.py`
- `src/fast_domain/arq/dependencies.py`
- `tests/unit_tests/arq/test_dependencies.py`
- `tests/unit_tests/arq/test_lifespan.py`
- `tests/integration_tests/test_arq_integration.py`
- `docs/guides/arq/arq_integration.md`

### 変更ファイル

- `src/fast_domain/config.py`: ArqConfig 追加
- `src/fast_domain/__init__.py`: Arq lifespan 自動登録
- `pyproject.toml`: arq 依存追加（optional）
- `README.md`: Arq 機能の説明追加

### 影響なし

- 既存の CRUD デコレータ
- 既存の認証機能
- 既存のテスト（config.arq.enable=False がデフォルト）

## リスクと対策

### リスク 1: Redis 接続失敗

**対策**:
- 適切なエラーメッセージとログ
- タイムアウト設定（config.arq.timeout）
- 接続失敗時は FastAPI 起動を中断（raise）

### リスク 2: arq パッケージ未インストール

**対策**:
- enable=True なのに arq がない場合は ImportError
- エラーメッセージで `pip install fast-domain[arq]` を案内
- ドキュメントで明記

### リスク 3: テストでの Redis 依存

**対策**:
- Unit Tests は Mock を使用
- Integration Tests は fakeredis 使用
- CI/CD では fakeredis で十分

## 参考資料

- [Arq Documentation](https://arq-docs.helpmanual.io/)
- [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/)
- [mine-py の実装](../../../mine-py/src/workers/)
- [Auth 実装](../../src/fast_domain/auth/)

## タイムライン

- **Phase 1**: 基本実装（2-3時間）
- **Phase 2**: テスト実装（2-3時間）
- **Phase 3**: ドキュメント（1-2時間）

**合計**: 5-8時間（AI Agent で実施）

## 次のステップ

1. このプランをレビュー
2. 承認後、Phase 1 から順次実装開始
3. 各 Phase 完了後にレビュー
4. すべて完了後、Issue を completed に移動

---

**メモ**:
- auth 機能と一貫性のある設計
- オプショナル機能として追加（デフォルトは無効）
- mine-py からの移行を容易にする
- テストファーストで実装


