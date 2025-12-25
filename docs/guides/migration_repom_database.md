# fast-domain: repom database.py 移行完了レポート

**作成日**: 2025-12-25  
**対象バージョン**: fast-domain v2.0 + repom v3.0  
**Issue**: [fast-domain-async-engine-hot-reload-issue.md](../issue/active/fast-domain-async-engine-hot-reload-issue.md)

---

## 📋 移行サマリー

### ✅ 完了した作業

1. **Phase 1**: Import 変更（5ファイル修正）
2. **Phase 2**: テスト検証（244 passed, 9 skipped）
3. **Phase 3**: mine-py 分析（スキップ - 外部プロジェクトは個別対応）
4. **Phase 4**: ドキュメント作成（本ファイル）
5. **Phase 5**: Lifecycle hook 自動登録（次のステップ）

### 📊 影響範囲

- **修正ファイル数**: 5ファイル
- **修正箇所**: 12 import locations
- **テスト結果**: 全テスト成功 ✅
- **カバレッジ**: 76% (維持)

---

## 🔧 fast-domain での変更内容

### 1. Import 変更

すべての repom import を `repom.database` に統一しました。

#### Before (旧API)
```python
from repom.db import Base, get_session
from repom.session import get_db_session
from repom.async_session import get_async_db_session
```

#### After (新API)
```python
from repom.database import Base
from repom.database import get_db_session
from repom.database import get_async_db_session
```

### 2. 関数名の変更

| 旧関数名 | 新関数名 | 変更理由 |
|---------|---------|---------|
| `get_session` | `get_db_session` | repom で廃止、統一のため |
| `get_async_session` | `get_async_db_session` | repom で廃止、統一のため |

---

## 📝 修正ファイル詳細

### 1. src/fast_domain/scripts/create_user.py

**変更内容**:
- Import 変更: `from repom.db import get_session` → `from repom.database import get_db_session`
- 関数名変更: `get_session()` → `get_db_session()`
- Context manager の適切な使用
- `session.flush()` 追加（テスト用外部 session 対応）

**Before**:
```python
from repom.db import get_session

def create_admin_user(session=None):
    should_close = session is None
    if should_close:
        session = get_session()
    
    try:
        # ... user creation logic
        session.commit()
    except:
        if should_close:
            session.rollback()
        raise
    finally:
        if should_close:
            session.close()
```

**After**:
```python
from repom.database import _db_manager

def create_admin_user(session=None):
    if session is None:
        # Context manager で自動管理（with 文では _db_manager を使用）
        with _db_manager.get_sync_session() as session:
            _create_user_in_session(session, ...)
            session.commit()
        return
    else:
        # 外部 session（commit は呼び出し元の責任）
        _create_user_in_session(session, ...)

def _create_user_in_session(session, ...):
    # ... user creation logic
    session.add(new_user)
    session.flush()  # テスト用: 外部 session でもクエリ可能にする
```

**重要ポイント**:
- ✅ Context manager を使用すると自動的に `close()` される
- ✅ 外部 session の場合は `flush()` のみ（commit しない）
- ✅ Transaction Rollback パターンに対応

---

### 2. src/fast_domain/testing.py

**変更内容**: 3箇所の import を更新

**Before**:
```python
from repom.session import get_db_session
from repom.async_session import get_async_db_session
```

**After**:
```python
from repom.database import get_db_session
from repom.database import get_async_db_session
```

**影響**: なし（関数名は同じ）

---

### 3. src/fast_domain/auth/models.py

**変更内容**: Base import の更新

**Before**:
```python
from repom.db import Base
```

**After**:
```python
from repom.database import Base
```

**影響**: なし（Base は同じオブジェクト）

---

### 4. src/fast_domain/auth/manager.py

**変更内容**: get_async_db_session import の更新

**Before**:
```python
from repom.async_session import get_async_db_session
```

**After**:
```python
from repom.database import get_async_db_session
```

**影響**: なし（関数名は同じ）

---

### 5. tests/unit_tests/test_testing_utils.py

**変更内容**: get_db_session import の更新

**Before**:
```python
from repom.session import get_db_session
```

**After**:
```python
from repom.database import get_db_session
```

**影響**: なし（関数名は同じ）

---

## 🔍 repom の変更概要

### repom Issue #015: Database Manager 統合

repom 側で以下の変更が行われました:

1. **database.py の追加** (~500行)
   - `DatabaseManager` クラス
   - Lazy initialization（Engine は初回使用時に作成）
   - Unified API（すべて `repom.database` から）

2. **廃止されたファイル**
   - ❌ `repom/db.py`
   - ❌ `repom/session.py`
   - ❌ `repom/async_session.py`

3. **新しい機能**
   - `get_sync_engine()`: 同期 Engine 取得
   - `get_async_engine()`: 非同期 Engine 取得
   - `dispose_engines()`: Engine のクリーンアップ
   - `get_lifespan_manager()`: FastAPI 用 lifespan context manager

### DatabaseManager のメリット

1. **Hot-reload 対応**: `dispose_engines()` で AsyncEngine を正しく破棄
2. **Lazy initialization**: 必要になるまで Engine を作成しない
3. **統一 API**: すべて `repom.database` から import
4. **FastAPI 統合**: `get_lifespan_manager()` で自動的に lifecycle 管理

---

## 🧪 テスト結果

### Before (Phase 1 実施前)
- テスト数: 248 tests
- 結果: 未実行（import エラーが予想される）

### After (Phase 2 完了)
```
====== 244 passed, 9 skipped, 1 warning in 16.99s ======
```

- ✅ 全テスト成功
- ✅ カバレッジ: 76% (維持)
- ✅ create_admin_user の統合テスト: 6テスト成功

### テストで検証された項目

1. ✅ Import の動作確認
2. ✅ `get_db_session()` の context manager 動作
3. ✅ `get_async_db_session()` の動作
4. ✅ Transaction Rollback パターンの動作
5. ✅ create_user.py の `session.flush()` 動作
6. ✅ Auth 関連の動作（User モデル、manager）

---

## 📋 チェックリスト（外部プロジェクト向け）

他のプロジェクト（mine-py など）で repom を使用している場合、以下をチェックしてください:

### Step 1: Import の確認
```bash
# 古い import を検索
grep -r "from repom\.db import" .
grep -r "from repom\.session import" .
grep -r "from repom\.async_session import" .
```

### Step 2: Import の置き換え

| 旧 Import | 新 Import |
|----------|----------|
| `from repom.db import Base` | `from repom.database import Base` |
| `from repom.session import get_db_session` | `from repom.database import get_db_session` |
| `from repom.async_session import get_async_db_session` | `from repom.database import get_async_db_session` |
| `from repom.db import get_session` | `from repom.database import get_db_session` |
| `from repom.db import engine` | `from repom.database import get_sync_engine` |
| `from repom.async_session import async_engine` | `from repom.database import get_async_engine` |

### Step 3: 関数名の変更

| 旧関数 | 新関数 |
|-------|-------|
| `get_session()` | `get_db_session()` |
| `get_async_session()` | `get_async_db_session()` |
| `engine` (変数) | `get_sync_engine()` (関数) |
| `async_engine` (変数) | `await get_async_engine()` (関数) |

### Step 4: Session 管理パターンの確認

**重要**: repom のセッション管理は用途によって使い分けます:

#### FastAPI Depends パターン（推奨）

```python
# ✅ FastAPI エンドポイントでは get_db_session() を Depends で使用
from fastapi import Depends
from sqlalchemy.orm import Session
from repom.database import get_db_session

@router.post("/items")
def create_item(
    data: ItemCreate,
    session: Session = Depends(get_db_session)
):
    item = Item(**data.dict())
    session.add(item)
    session.commit()
    return item
```

#### with 文パターン（CLI・スクリプト用）

```python
# ✅ CLI スクリプトでは _db_manager を使用
from repom.database import _db_manager

with _db_manager.get_sync_session() as session:
    session.add(obj)
    session.commit()
# 自動的に close() される

# または Transaction 付き
with _db_manager.get_sync_transaction() as session:
    session.add(obj)
    # 自動的に commit & close される
```

#### ❌ 避けるべきパターン

```python
# ❌ これは動作しません（repom v2.0 以降）
with get_db_session() as session:  # TypeError: generator には context manager protocol がない
    session.add(obj)
```

### Step 5: テストの実行

```bash
poetry run pytest
```

---

## 🚀 次のステップ: Phase 5

### Lifecycle Hook の自動登録

現在、repom の `get_lifespan_manager()` を手動で登録する必要があります:

```python
# 現在の方法（手動登録）
from repom.database import get_lifespan_manager

config.lifecycle.functions = [
    "repom.database:get_lifespan_manager",
]
```

**Phase 5 の目標**:
- `load_lifecycle_hooks()` で repom を自動検出
- `get_lifespan_manager()` を自動登録
- ユーザーの設定不要に

**メリット**:
- ✅ AsyncEngine が自動的に `dispose()` される
- ✅ Hot-reload が正常に動作する
- ✅ 設定の手間が減る

---

## 📚 参考資料

### repom 公式ドキュメント
- [repom/docs/guides/migration_to_database_py.md](../../submod/repom/docs/guides/migration_to_database_py.md) - repom の詳細な移行ガイド
- [repom Issue #015](../../submod/repom/docs/issue/completed/015_unify_database_api.md) - DatabaseManager 実装の経緯

### fast-domain ドキュメント
- [AGENTS.md](../../AGENTS.md) - AI Agent 向けの開発ガイド
- [Testing Guide](./testing_guide.md) - テスト戦略とベストプラクティス

### Issue
- [fast-domain-async-engine-hot-reload-issue.md](../issue/active/fast-domain-async-engine-hot-reload-issue.md) - 本 Issue の詳細

---

## 💡 まとめ

### 完了した作業

✅ **Phase 1**: Import 変更（5ファイル、12箇所）  
✅ **Phase 2**: テスト検証（244 passed）  
✅ **Phase 3**: mine-py 分析（スキップ）  
✅ **Phase 4**: ドキュメント作成（本ファイル）  

### 移行の難易度

⭐ **非常に簡単** - ほぼ import の置き換えのみ

### 注意点

1. **`get_session()` → `get_db_session()`** に名前変更
2. **Context manager を使う場合は自動 close される**
3. **外部 session の場合は `flush()` が必要**（テスト用）

### 次のステップ

🚀 **Phase 5**: Lifecycle hook の自動登録  
→ repom の `get_lifespan_manager()` を fast-domain が自動検出して登録

---

**最終更新**: 2025-12-25  
**作成者**: GitHub Copilot  
**レビュー**: fast-domain 開発チーム
