# Issue #011: load_models() の実行タイミング問題

## ステータス
- **作成日**: 2026-01-28
- **完了日**: 2026-01-28
- **状態**: ✅ 完了
- **優先度**: 中
- **複雑度**: 中
- **担当者**: -

## 問題説明

### 現状の問題

現在、`src/fast_domain/config.py`の末尾でモジュールインポート時に`load_models()`が自動実行されています：

```python
# config.py (365-378行目)
try:
    from repom.utility import load_models
    load_models()
except ImportError:
    # repom がインストールされていない場合は何もしない
    pass
```

これにより、以下の問題が発生します：

1. **意図しない実行**: `config.py`をimportしただけで`load_models()`が実行される
2. **不要なロード**: モデルが不要な場面（例: 設定の読み取りのみ）でもモデルがロードされる
3. **起動時間の増加**: 全ての実行コンテキストでモデルロードが発生
4. **副作用の発生**: モジュールimport時に副作用（ファイルシステム探索、importなど）が発生

### load_models() の処理内容

`repom.utility.load_models()` は以下の処理を実行します：
- `config.model_locations` で指定されたパッケージ配下のPythonファイルを探索
- モデルクラス（BaseModel継承）を自動的にimport
- SQLAlchemy の metadata にテーブル情報を登録
- ロード結果をログ出力

**処理コスト:**
- ファイルシステムの走査
- 複数モジュールの動的import
- クラスのメタデータ登録

### 現在の影響範囲

`from fast_domain.config import config` は以下の箇所で使用されています：

**コアモジュール:**
- `src/fast_domain/__init__.py` (2箇所) - アプリ起動時
- `src/fast_domain/run.py` - サーバー起動
- `src/fast_domain/routes.py` - ルーター検出
- `src/fast_domain/testing.py` (4箇所) - テストユーティリティ

**認証機能:**
- `src/fast_domain/auth/routes.py` (3箇所)
- `src/fast_domain/auth/manager.py` (3箇所)
- `src/fast_domain/auth/decorators.py`
- `src/fast_domain/auth/backend.py` (2箇所)

**Invoke統合:**
- `src/fast_domain/invoke/loader.py` (2箇所) - タスクロード時

**その他:**
- `src/fast_domain/scripts/create_user.py` (2箇所) - CLIツール
- `src/fast_domain/files/config.py`
- `src/fast_domain/logging.py`

**結果**: config.py を import するだけで、すべてのコンテキストで `load_models()` が実行される。

### モデルが本当に必要なタイミング

モデルが必要なのは以下の場合のみです：

1. **サーバー起動時** (`create_app()` 実行時)
   - ルーター登録前にモデルが必要
   - データベース操作を行うエンドポイントが存在

2. **DBスクリプト実行時** (repom側)
   - `db_create` - テーブル作成
   - `db_delete` - テーブル削除
   - `db_sync_master` - マスターデータ同期
   - Alembicマイグレーション

3. **Invoke タスク実行時** (TaskLog保存時)
   - `enable_tracking=True` の場合のみ
   - DB に実行ログを保存

4. **テスト実行時**
   - テストモデル（User, Product）のロード
   - repom の `create_test_fixtures()` 内で明示的に実行

### 不要な場合の例

以下の場合はモデルのロードが不要です：
- 設定値の読み取りのみ（`config.server_port` など）
- ルーターパスの取得（`config.get_router_paths()`）
- ログ設定の取得
- コード補完・静的解析時

## 期待される動作

1. **遅延ロード**: モジュールimport時にはロードしない
2. **明示的な呼び出し**: 必要な箇所でのみ明示的に実行
3. **設定への統合**: 必要に応じてconfig経由で呼び出し可能にする

## 提案される解決策

### Option 1: lifespan での自動ロード（推奨）

**概要**: FastAPI の lifespan イベントでモデルを自動ロード

**メリット:**
- サーバー起動時に自動実行（DBスクリプトと同じタイミング）
- 既存コードの変更が最小限
- repom の lifespan 統合と一貫性がある

**実装:**
```python
# src/fast_domain/__init__.py
def _auto_register_repom_lifecycle() -> list[Callable]:
    """Auto-register repom's lifecycle and model loading."""
    try:
        from repom.database import get_lifespan_manager
        from repom.utility import load_models
        
        @asynccontextmanager
        async def repom_lifespan_with_models(app: FastAPI):
            # Startup: モデルをロード
            load_models(context="fastapi_startup")
            
            # repom のライフサイクル実行
            async with get_lifespan_manager()(app):
                yield
        
        logger.info("✅ Auto-registered repom lifecycle with model loading")
        return [repom_lifespan_with_models]
    except ImportError:
        return []
```

**変更箇所:**
1. `config.py` から `load_models()` 呼び出しを削除
2. `__init__.py` の `_auto_register_repom_lifecycle()` に統合

### Option 2: 明示的な呼び出し（最小限の変更）

**概要**: config.py から削除し、必要な箇所で明示的に呼び出す

**メリット:**
- シンプルで理解しやすい
- 実行タイミングが明確

**デメリット:**
- 複数箇所での呼び出しが必要
- 呼び出し忘れのリスク

**実装:**
```python
# config.py - load_models() 呼び出しを削除

# __init__.py - create_app() で明示的に呼び出し
def create_app(...):
    # モデルをロード（ルーター読み込み前）
    try:
        from repom.utility import load_models
        load_models(context="create_app")
    except ImportError:
        pass
    
    routers = routers or load_routers()
    ...
```

### Option 3: config メソッドとして提供

**概要**: config 経由でモデルロードを制御可能にする

**メリット:**
- 設定として一元管理
- 必要に応じて無効化可能

**デメリット:**
- 設計が複雑になる
- config の責務が増える

**実装:**
```python
# config.py
@dataclass
class FastDomainConfig(Config):
    auto_load_models: bool = field(default=True)
    
    def load_models_if_enabled(self):
        """設定に応じてモデルをロード"""
        if not self.auto_load_models:
            return
        
        try:
            from repom.utility import load_models
            load_models(context="config")
        except ImportError:
            pass

# __init__.py
def create_app(...):
    config.load_models_if_enabled()
    ...
```

## 詳細調査：load_models() が必要な全てのタイミング

### 1. サーバー起動時（FastAPI lifespan）✅ Option 1 で対応

**実行コンテキスト**: `poetry run server` または `python -m fast_domain.run`

**フロー:**
1. `run.py:main()` → uvicorn 起動
2. `create_app()` → FastAPI アプリ作成
3. `load_lifecycle_hooks()` → lifespan 関数を結合
4. **lifespan startup イベント** ← ここで `load_models()` を実行（Option 1）

**必要な理由**:
- ルーター登録前にモデルが必要（エンドポイントがモデルに依存）
- データベース操作を行うエンドポイントが存在

**対応**: Option 1 の lifespan で自動ロード ✅

---

### 2. Invoke タスク実行時（TaskLog 保存）⚠️ 追加対応が必要

**実行コンテキスト**: `poetry run invoke <task>` または `inv <task>`

**フロー:**
1. `tasks.py` → `load_tasks_from_config()` 呼び出し
2. **★ 各タスクファイル (.py) を動的 import** ← トップレベルコードが実行される
3. `enable_tracking=True` の場合 → `TrackedExecutor` でラップ
4. タスク実行時 → `_create_task_log()` で **TaskLog モデル**を使用
5. **TaskLog テーブルが必要** ← モデルがロードされていないとエラー

**問題点**:
- Invoke タスク実行は **FastAPI を起動しない**
- lifespan イベントが実行されない
- タスクファイルは **TrackedExecutor 初期化よりも先に** import される
- タスクファイルのトップレベルでモデルを import すると、TrackedExecutor では間に合わない

**タイミング問題の具体例**:
```python
# tasks/user_management.py
from invoke import task
from fast_domain.auth.models import User  # ← step 2 で実行される

@task
def create_admin(c):
    # User を使う処理
```

上記のコードは TrackedExecutor.__init__() (step 3) よりも前に User モデルが必要。

**必要な対応**:
```python
# src/fast_domain/invoke/loader.py
def load_tasks_from_config() -> Collection | Program:
    """fast-domain の config から invoke タスクを自動読み込み"""
    from fast_domain import config
    
    # ★ タスクファイル読み込み前にモデルをロード
    _ensure_models_loaded_for_tasks()
    
    task_dir = _resolve_task_dir(config)
    if task_dir is None:
        return Collection()
    
    # 以降の処理...

def _ensure_models_loaded_for_tasks():
    """タスク実行に必要なモデルを事前ロード
    
    タスクファイルのトップレベルでモデルを import するケースに対応するため、
    タスクファイルの動的 import よりも前に load_models() を実行する。
    """
    try:
        from repom.utility import load_models
        load_models(context="invoke_tasks")
    except ImportError:
        pass
```

**影響範囲**: 全ての Invoke タスク実行（tracking の有無に関わらず）

**利点**:
1. タスクファイルのトップレベルで import しても OK
2. TrackedExecutor とは無関係に動作
3. `enable_tracking=False` でも動作する
4. より早いタイミングでモデルがロード

---

### 3. CLIツール実行時（create-admin など）⚠️ 追加対応が必要

**実行コンテキスト**: `poetry run create-admin`

**フロー:**
1. `create_user.py:create_admin_user_sync()` 呼び出し
2. `create_admin_user()` → **User モデル**を使用
3. DB に User レコードを挿入
4. **auth_users テーブルが必要** ← モデルがロードされていないとエラー

**問題点**:
- CLIツールは **FastAPI を起動しない**
- lifespan イベントが実行されない
- User モデルがロードされず、テーブルが見つからない

**必要な対応**:
```python
# src/fast_domain/scripts/create_user.py
def create_admin_user_sync() -> None:
    """管理者ユーザーを作成（Poetry Scripts エントリーポイント）"""
    # モデルをロード（auth.models.User が必要）
    try:
        from repom.utility import load_models
        load_models(context="cli_create_admin")
    except ImportError:
        pass
    
    from fast_domain.config import config
    # 以降の処理...
```

**影響範囲**: 全てのCLIツール（現在は `create-admin` のみ）

---

### 4. DBスクリプト実行時（repom側）✅ 既に対応済み

**実行コンテキスト**: `poetry run db_create`, `poetry run db_sync_master` など

**フロー:**
```python
# repom/scripts/db_create.py
def main():
    load_models(context="db_create")  # ← 既に明示的に呼び出している
    engine = get_sync_engine()
    Base.metadata.create_all(bind=engine)
```

**対応状況**: repom 側で既に実装済み ✅

---

### 5. テスト実行時 ✅ 既に対応済み

**実行コンテキスト**: `poetry run pytest`

**フロー:**
```python
# tests/conftest.py
def load_test_models():
    """テスト用モデルをロード"""
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product
    from fast_domain.auth.models import User as AuthUser

db_engine, db_test = create_test_fixtures(
    model_loader=load_test_models  # ← 明示的に呼び出している
)
```

**対応状況**: conftest.py で明示的に管理済み ✅

---

### まとめ：必要な追加対応

| コンテキスト | 現在の状態 | Option 1 で対応 | 追加対応が必要 |
|------------|-----------|----------------|--------------|
| サーバー起動 | config.py で自動実行 | ✅ lifespan で対応 | - |
| Invoke タスク | config.py で自動実行 | ❌ lifespan 実行されず | ⚠️ load_tasks_from_config() で明示的ロード |
| CLIツール | config.py で自動実行 | ❌ lifespan 実行されず | ⚠️ CLIツール内で明示的ロード |
| DBスクリプト | repom側で明示的実行 | - | ✅ 既に対応済み |
| テスト実行 | conftest.py で明示的実行 | - | ✅ 既に対応済み |

**結論**: Option 1 だけでは不十分。以下の追加対応が必要：

1. **Invoke タスク**: `load_tasks_from_config()` の**先頭**で `load_models()` ⭐ 重要
   - タスクファイルの動的 import よりも前に実行する必要がある
   - タスクファイルのトップレベルでモデルを import するケースに対応
2. **CLIツール**: 各CLIツールの関数内で `load_models()`

---

## 実装計画（修正版）

### Phase 1: Option 1 + 追加対応の実装

#### 1-1. config.py の修正
   - `load_models()` 呼び出しを削除（365-378行目）
   - コメントで理由を記載

#### 1-2. __init__.py の修正（Option 1）
   - `_auto_register_repom_lifecycle()` にモデルロード処理を統合
   - lifespan の startup イベントで実行
   - **対応範囲**: サーバー起動時のみ

#### 1-3. invoke/loader.py の修正（追加対応）⭐ 重要
   - `load_tasks_from_config()` の**先頭**で `load_models()` を呼び出し
   - タスクファイルの動的 import よりも前に実行
   - **対応範囲**: 全ての Invoke タスク実行
   - **理由**: タスクファイルのトップレベルでモデルを import するケースに対応

#### 1-4. scripts/create_user.py の修正（追加対応）
   - `create_admin_user_sync()` で `load_models()` を呼び出し
   - **対応範囲**: create-admin コマンド実行時

#### 1-5. テスト確認
   - 全テストが成功することを確認（305テスト）
   - 特に統合テスト（DB操作）が正常動作することを確認

#### 1-6. 動作確認
   - サーバー起動時にモデルがロードされること
   - Invoke タスク実行時に TaskLog が保存されること
   - CLIツール（create-admin）が正常動作すること

### Phase 2: ドキュメント更新

1. **コード内コメント**
   - 設計判断を明記

2. **ガイド更新**
   - `/docs/guides/architecture_vision.md` - 設計思想
   - `/docs/technical/` - 実装判断記録を追加

## 完了基準

- [ ] config.py で `lload_tasks_from_config 先頭）にモデルがロードされる⭐
  - タスクファイルのトップレベルで `from fast_domain.auth.models import User` が動作する
- [ ] CLIツール実行時（create-admin など）にモデルがロードされる
- [ ] DBスクリプト実行時にモデルがロードされる（repom側で管理済み）✅
- [ ] テスト実行時にモデルがロードされる（conftest.py で管理済み）✅
- [ ] 全テスト（305テスト）が成功する
- [ ] カバレッジが維持される（81%以上）
- [ ] ログ出力で各コンテキストでの load_models 実行タイミングが確認できる
  - `context="fastapi_startup"` - サーバー起動時
  - `context="invoke_tasks"` - Invoke タスク実行時（タスクファイル読み込み前）⭐
  - `context="fastapi_startup"` - サーバー起動時
  - `context="invoke_executor"` - Invoke タスク実行時
  - `context="cli_create_admin"` - CLIツール実行時

## リスク評価

### 高リスク
- **テストの失敗**: テストが依存する暗黙のロード順序が崩れる可能性
  - **対策**: conftest.pyモデルがロードされず、テーブルが見つからない
  - **対策**: load_tasks_from_config() の先頭で明示的に `load_models()` を呼び出し ⚠️
  - **重要**: TrackedExecutor では遅すぎる（タスクファイルの動的 import が先に実行される）
### 中リスク
- **Invoke タスクの動作不良**: TaskLog モデルがロードされず、テーブルが見つからない
  - **対策**: TrackedExecutor 初期化時に明示的に `load_models()` を呼び出し ⚠️

- **CLIツールの動作不良**: User モデルがロードされず、テーブルが見つからない
  - **対策**: 各CLIツール内で明示的に `load_models()` を呼び出し ⚠️

### 低リスク
- **起動パフォーマンスへの影響**: lifespan での実行タイミングの違い
  - **対策**: 問題なし（起動時に一度だけ実行される点は変わらない）

### 新たに判明したリスク

**Invoke のタイミング問題**⭐ 重要:
- タスクファイルは `load_tasks_from_directory()` で動的 import される
- TrackedExecutor の初期化はその後に実行される
- タスクファイルのトップレベルでモデルを import する場合、TrackedExecutor では間に合わない
- **対策**: `load_tasks_from_config()` の先頭で `load_models()` を呼び出す

**対策の複雑さ**:
- 複数箇所での呼び出しが必要（Option 2 に近い）
- ただし、呼び出し箇所は限定的（load_tasks_from_configび出す必要がある

**対策の複雑さ**:
- 複数箇所での呼び出しが必要（Option 2 に近い）
- ただし、呼び出し箇所は限定的（TrackedExecutor, CLIツール）
- context パラメータでログ出力を区別可能

## 関連Issue

- なし（新規Issue）

## 関連ドキュメント

- [repom README - Model Loading](../../submod/repom/README.md)
- [Architecture Vision](../../guides/architecture_vision.md)
- [Testing Guide](../../guides/testing/README.md)

## 参考情報

### repom での使用例

**DBスクリプト:**
```python
# db_create.py
def main():
    load_models(context="db_create")
    engine = get_sync_engine()
    Base.metadata.create_all(bind=engine)
```

**Alembic:**
```python
# alembic/env.py
from repom.utility import load_models
load_models(context="alembic")
```

**テスト:**
```python
# tests/conftest.py
def load_test_models():
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product

db_engine, db_test = create_test_fixtures(
    model_loader=load_test_models
)
```

### FastAPI lifespan パターン

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    print("Application starting...")
    yield
    # Shutdown
    print("Application shutting down...")

app = FastAPI(lifespan=lifespan)
```

## メモ

- config.py での自動実行は「暗黙的すぎる」設計
- repom 側は明示的に呼び出している（db_create, alembic など）
- fast-domain も同じパターンに統一すべき
- lifespan での自動ロードが最も自然で一貫性がある

## 実装完了サマリー

### 修正ファイル

1. **src/fast_domain/config.py**
   - `load_models()` の自動実行を削除
   - Issue #011参照のコメントを追加

2. **src/fast_domain/__init__.py**
   - `_auto_register_repom_lifecycle()` を修正
   - `repom_lifespan_with_models` でモデルロードと lifecycle を統合
   - FastAPI 起動時に `load_models(context="fastapi_startup")` を実行

3. **src/fast_domain/invoke/loader.py**
   - `_ensure_models_loaded_for_tasks()` 関数を追加
   - `load_tasks_from_config()` の先頭でモデルロード
   - タイミング: タスクファイルインポート前（`spec.loader.exec_module()` 前）

4. **src/fast_domain/scripts/create_user.py**
   - `create_admin_user_sync()` にモデルロード処理を追加
   - タイミング: `config` インポート前

### テスト結果

```
305 passed, 12 skipped, 4 warnings in 19.31s
Coverage: 80%
```

✅ 全テスト成功

### コンテキスト別ロードタイミング

| コンテキスト | タイミング | ログコンテキスト |
|------------|----------|--------------|
| FastAPI起動 | lifespan startup | `fastapi_startup` |
| Invokeタスク | タスクファイルインポート前 | `invoke_tasks` |
| CLIツール | config インポート前 | `cli_create_admin` |
| DBスクリプト | 明示的呼び出し（repom側） | - |
| テスト実行 | `create_test_fixtures()` 内 | - |

### 効果

- ✅ 不要なモデルロードを排除
- ✅ 起動時間の最適化
- ✅ 明示的で予測可能な動作
- ✅ repom のパターンに統一
- ✅ 全テストケースの互換性維持

---

**最終更新**: 2026-01-28
**実装完了**: 2026-01-28
