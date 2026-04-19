# Issue #005: Lifecycle Hooks の実装

## ステータス
- **作成日**: 2025-11-21
- **完了日**: 2025-12-21
- **優先度**: 中
- **複雑度**: 中
- **状態**: ✅ 完了

## 問題説明

fast-domain を利用する親プロジェクト（例: mine-py）で、アプリケーションのライフサイクル（起動/終了時の処理）をカスタマイズしたい。

### 具体的なユースケース（mine-py）

- **複数のライフサイクル処理が必要**
  - データベース接続の初期化と終了
  - Arq Redis Pool の初期化と終了（DB に依存）
  - その他のリソース管理

- **依存関係の順序保証が必要**
  - 起動時: DB → Redis の順で初期化
  - 終了時: Redis → DB の順でクリーンアップ（LIFO）

### 現状の問題

- fast-domain の `src/fast_domain/__init__.py` の `create_app()` では lifespan パラメータを受け取れない
- mine-py 側で独自の lifespan を設定する方法がない
- 複数の lifespan を組み合わせる仕組みがない
- 現在の fast-domain は lifespan を使用していない

## 要件

### 基本要件

親プロジェクトから **config_hook** を通じて複数の lifecycle 関数を設定できるようにする。

### 設計方針（確定）

既存の `config_hook` パターンを活用し、mine-py 側で以下のように設定できるようにする:

```python
# mine-py/src/mine_py/__init__.py
if type(config).__name__ == 'FastDomainConfig':
    config.router_paths = ['src.routes', 'src.domains.timeblocks.api']
    config.lifecycle_hooks = [
        'src.db.lifespan:database_lifespan',  # 1番目: DB接続
        'src.workers.arq_helper:redis_lifespan',  # 2番目: Redis（DBに依存）
    ]
```

```python
# mine-py/src/db/lifespan.py
from contextlib import asynccontextmanager
from fastapi import FastAPI
import logging

logger = logging.getLogger(__name__)

@asynccontextmanager
async def database_lifespan(app: FastAPI):
    """Database connection lifespan."""
    # Startup
    logger.info("Initializing database connection...")
    await init_db()
    logger.info("Database connection initialized")
    
    yield
    
    # Shutdown
    logger.info("Closing database connection...")
    await close_db()
    logger.info("Database connection closed")
```

```python
# mine-py/src/workers/arq_helper.py
from contextlib import asynccontextmanager
from fastapi import FastAPI
import logging

logger = logging.getLogger(__name__)

@asynccontextmanager
async def redis_lifespan(app: FastAPI):
    """Arq Redis Pool lifespan (depends on database)."""
    # Startup
    logger.info("Initializing Arq Redis Pool...")
    pool = await get_redis_pool()
    await pool.ping()
    logger.info("Arq Redis Pool initialized")
    
    yield
    
    # Shutdown
    logger.info("Closing Arq Redis Pool...")
    await close_redis_pool()
    logger.info("Arq Redis Pool closed")
```

### 重要な仕様

1. **複数 lifecycle hooks の統合**
   - 配列の順序で起動処理を実行
   - 終了処理は逆順（LIFO）で実行
   - 依存関係を考慮した順序を保証

2. **エラーハンドリング**
   - lifecycle hook のロードに失敗した場合、**ERROR ログを出力して起動を中断**
   - 例外を raise して呼び出し元に伝播
   - 開発中のバグを早期発見

3. **命名**
   - `lifecycle_hooks` - 汎用的で FastAPI 以外でも通じる名称

## 検討事項

### 1. 設定方法（確定）

#### 採用: 配列で複数のインポートパスを指定

```python
@dataclass
class FastDomainConfig(Config):
    # lifecycle関数のインポートパスのリスト（'module:function' 形式）
    # 配列の順序で起動処理を実行、終了処理は逆順（LIFO）
    lifecycle_hooks: list[str] = field(default_factory=list)
```

**メリット:**
- 複数の lifecycle を組み合わせ可能
- 依存関係を考慮した順序を保証
- 起動: 配列の順序通り、終了: 逆順（LIFO）
- 既存の `router_paths` と同様のパターン

**実装例:**
```python
config.lifecycle_hooks = [
    'src.db.lifespan:database_lifespan',  # 1番目
    'src.workers.arq_helper:redis_lifespan',  # 2番目（DBに依存）
]
# 起動: database → redis
# 終了: redis → database（逆順）
```

### 2. 実装箇所（確定）

#### create_app() に lifespan パラメータを追加

```python
def create_app(
    *,
    routers: Iterable[APIRouter] | None = None,
    include_shared: bool = True,
    shared_routers: Iterable[APIRouter] | None = None,
    docs_url: str | None = "/docs",
    redoc_url: str | None = "/redoc",
    openapi_url: str | None = "/openapi.json",
    lifespan: Optional[Callable] = None,  # 追加
) -> FastAPI:
    """Application factory used by uvicorn entry points."""
    app = FastAPI(
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,  # 追加
    )
    # ... 以下同じ
```

#### __getattr__() で lifecycle hooks を読み込む

```python
def __getattr__(name: str):
    """Lazy initialization of the app instance."""
    global _app
    if name == "app":
        if _app is None:
            lifespan_func = load_lifecycle_hooks()  # 新規関数
            _app = create_app(routers=load_routers(), lifespan=lifespan_func)
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
```

#### load_lifecycle_hooks() 関数を新規作成

```python
def load_lifecycle_hooks() -> Optional[Callable]:
    """Load and combine lifecycle hooks from configured lifecycle_hooks.
    
    Returns:
        Combined lifespan function if configured, None otherwise.
        
    Raises:
        ImportError: モジュールまたは関数が見つからない場合
        ValueError: lifecycle_hook の形式が不正な場合
    """
    from fast_domain.config import config
    
    if not config.lifecycle_hooks:
        return None
    
    lifecycle_funcs = []
    for hook in config.lifecycle_hooks:
        try:
            # 'module:function' 形式をパース
            if ':' not in hook:
                raise ValueError(
                    f"Invalid lifecycle_hook format: '{hook}'. "
                    f"Expected 'module:function'"
                )
            
            module_path, func_name = hook.split(':', 1)
            module = import_module(module_path)
            lifecycle_func = getattr(module, func_name)
            
            lifecycle_funcs.append(lifecycle_func)
            logger.info(f"Loaded lifecycle hook: {hook}")
        except Exception as e:
            logger.error(
                f"Failed to load lifecycle hook '{hook}': {e}",
                exc_info=True
            )
            raise  # 起動を中断
    
    # 複数の lifecycle を統合
    return _combine_lifecycle_hooks(lifecycle_funcs)


def _combine_lifecycle_hooks(
    lifecycle_funcs: list[Callable]
) -> Callable:
    """Combine multiple lifecycle functions into one.
    
    Args:
        lifecycle_funcs: List of lifecycle functions to combine.
        
    Returns:
        Combined lifecycle function.
        
    Note:
        - Startup: Execute in array order
        - Shutdown: Execute in reverse order (LIFO)
    """
    @asynccontextmanager
    async def combined_lifespan(app: FastAPI):
        """Combined lifecycle manager."""
        contexts = []
        
        # Startup: 順番通りに実行
        for lifecycle_func in lifecycle_funcs:
            ctx = lifecycle_func(app)
            await ctx.__aenter__()
            contexts.append(ctx)
            logger.debug(f"Lifecycle startup: {lifecycle_func.__name__}")
        
        yield
        
        # Shutdown: 逆順で実行（LIFO）
        for ctx in reversed(contexts):
            await ctx.__aexit__(None, None, None)
            logger.debug(f"Lifecycle shutdown: {ctx}")
    
    return combined_lifespan
```

### 3. エラーハンドリング（確定）

- lifecycle_hooks が設定されているが関数をロードできない場合
  - **ERROR ログを出力**（詳細なスタックトレース付き）
  - **例外を raise してアプリケーション起動を中断**
  - 理由: 開発中のバグを早期発見し、本番環境での予期しない動作を防ぐ

```python
except Exception as e:
    logger.error(
        f"Failed to load lifecycle hook '{hook}': {e}",
        exc_info=True  # スタックトレース出力
    )
    raise  # 起動を中断
```

### 4. テスト戦略

#### Unit Tests

- `load_lifecycle_hooks()` のテスト
  - 正常系: 有効な lifecycle_hooks から関数をロード
  - 正常系: 複数の lifecycle hooks をロード
  - 正常系: 空の lifecycle_hooks（None を返す）
  - 異常系: 無効な module:function 形式 → ValueError
  - 異常系: モジュールが存在しない → ImportError
  - 異常系: 関数が存在しない → AttributeError

- `_combine_lifecycle_hooks()` のテスト
  - 正常系: 単一の lifecycle hook
  - 正常系: 複数の lifecycle hooks（起動順序、終了逆順を確認）
  - 正常系: startup/shutdown の実行順序を検証

#### Integration Tests

- 実際の lifecycle 関数を使った統合テスト
  - テスト用の lifecycle 関数を複数用意
  - 起動時・終了時の処理が正しい順序で実行されることを確認
  - 実際のアプリケーション起動をシミュレート

## 実装計画

### Phase 1: 基本実装
1. ✅ Issue #006 仕様確定
2. `FastDomainConfig` に `lifecycle_hooks` フィールドを追加
3. `load_lifecycle_hooks()` 関数を実装（文字列パース、インポート、エラーハンドリング）
4. `_combine_lifecycle_hooks()` 関数を実装（複数 lifecycle の統合、LIFO）
5. `create_app()` に `lifespan` パラメータを追加
6. `__getattr__()` で `load_lifecycle_hooks()` を呼び出し

### Phase 2: テスト実装
1. Unit Tests: `load_lifecycle_hooks()` のテスト（正常系・異常系）
2. Unit Tests: `_combine_lifecycle_hooks()` のテスト（順序検証）
3. Integration Tests: 実際の lifecycle 動作確認（複数フック、順序）
4. カバレッジ確認（65%以上維持）

### Phase 3: ドキュメント
1. `docs/guides/lifecycle_hooks_guide.md` を作成
2. README.md にサンプルを追加
3. mine-py での実装例を記載
4. エラーハンドリングのベストプラクティスを記載

## 完了基準

- [x] `FastDomainConfig.lifecycle_hooks` を実装 ✅
- [x] `load_lifecycle_hooks()` を実装（エラーハンドリング含む） ✅
- [x] `_combine_lifecycle_hooks()` を実装（LIFO 順序保証） ✅
- [x] `create_app()` に lifespan パラメータを追加 ✅
- [x] Unit Tests が追加され、すべて成功 ✅
  - [x] `load_lifecycle_hooks()` の正常系・異常系（6テスト） ✅
  - [x] `_combine_lifecycle_hooks()` の順序検証（3テスト） ✅
  - [x] 全フロー統合テスト（1テスト） ✅
- [x] Integration Tests が追加され、すべて成功 ✅
  - [x] 複数 lifecycle hooks の動作確認（5テスト） ✅
  - [x] 起動・終了の順序検証 ✅
  - [x] エラーハンドリング（2テスト） ✅
  - [x] config からの読み込み（1テスト） ✅
- [x] カバレッジが維持される（65% → 現在も維持） ✅
- [x] ドキュメントが作成される ✅
  - [x] `docs/guides/lifecycle_hooks_guide.md` ✅
- [ ] mine-py で実際に動作確認（外部プロジェクト）

## 関連ドキュメント

- [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/)
- [Router Discovery](../../../src/fast_domain/routes.py) - 同様のインポートパターン
- [config_hook パターン](../../../src/fast_domain/config_hook.py) - 設定のフック機構

## 参考実装

### mine-py での使用例（複数 lifecycle hooks）

```python
# mine-py/src/mine_py/__init__.py
from _.ConfigHook import get_config_from_hook

config = get_config_from_hook()

if type(config).__name__ == 'FastDomainConfig':
    config.router_paths = ['src.routes', 'src.domains.timeblocks.api']
    config.lifecycle_hooks = [
        'src.db.lifespan:database_lifespan',  # 1番目: DB接続
        'src.workers.arq_helper:redis_lifespan',  # 2番目: Redis（DBに依存）
    ]
```

```python
# mine-py/src/db/lifespan.py
from contextlib import asynccontextmanager
from fastapi import FastAPI
import logging

logger = logging.getLogger(__name__)

@asynccontextmanager
async def database_lifespan(app: FastAPI):
    """Database connection lifespan."""
    # Startup
    logger.info("Initializing database connection...")
    await init_db()
    logger.info("Database connection initialized successfully")
    
    yield
    
    # Shutdown
    logger.info("Closing database connection...")
    await close_db()
    logger.info("Database connection closed successfully")
```

```python
# mine-py/src/workers/arq_helper.py
from contextlib import asynccontextmanager
from fastapi import FastAPI
import logging

logger = logging.getLogger(__name__)

@asynccontextmanager
async def redis_lifespan(app: FastAPI):
    """Arq Redis Pool lifespan (depends on database)."""
    # Startup
    logger.info("Initializing Arq Redis Pool...")
    pool = await get_redis_pool()
    await pool.ping()
    logger.info("Arq Redis Pool initialized successfully")
    
    yield
    
    # Shutdown
    logger.info("Closing Arq Redis Pool...")
    await close_redis_pool()
    logger.info("Arq Redis Pool closed successfully")
```

### 実行順序

```
# アプリケーション起動時
1. database_lifespan の startup 処理
2. redis_lifespan の startup 処理

# アプリケーション終了時
1. redis_lifespan の shutdown 処理（逆順）
2. database_lifespan の shutdown 処理（逆順）
```

## 設計の決定事項

### 1. 命名: `lifecycle_hooks`

**選択理由:**
- 汎用的で FastAPI 以外でも通じる名称
- `lifespan` は FastAPI 固有の用語、`lifecycle` はより一般的
- `hooks` は複数の関数を組み合わせる意図が明確

**他の候補:**
- `lifespan_hooks` - FastAPI の用語に直接対応するが、やや限定的
- `lifespans` - シンプルだが配列の意味が不明確
- `app_hooks` - 汎用的すぎて何の hook か不明

### 2. データ型: `list[str]`

**選択理由:**
- 複数の lifecycle を組み合わせ可能
- 配列の順序で依存関係を制御
- `default_factory=list` で空リストをデフォルト値に

**他の候補:**
- `Optional[str]` - 単一のみ、依存関係を制御できない
- `Optional[Callable]` - 循環インポートのリスク

### 3. エラーハンドリング: 起動中断

**選択理由:**
- 開発中のバグを早期発見
- 本番環境での予期しない動作を防ぐ
- lifecycle が設定されているのにロードできないのは重大なエラー

**他の候補:**
- WARNING + 続行 - 開発中に問題を見逃すリスク

---

**次のステップ**: Phase 1 の実装開始

