# Session Management Update Guide (repom v2.0+)

> ⚠️ **重要**: repom v2.0 以降、セッション管理の方法が変更されました

---

## 📋 変更の概要

repom v2.0 から、`get_db_session()` / `get_db_transaction()` / `get_async_db_session()` は **FastAPI Depends 専用** の generator 関数になりました。

**結果**: `with` 文では使用できなくなりました。

---

## ✅ 正しい使い方

### FastAPI エンドポイント（変更なし）

```python
from fastapi import Depends
from sqlalchemy.orm import Session
from repom.database import get_db_session

@router.post("/items")
def create_item(
    data: ItemCreate,
    session: Session = Depends(get_db_session)  # ✅ OK（変更なし）
):
    repo = ItemRepository(session)
    item = repo.dict_save(data.dict())
    session.commit()
    return item
```

### CLI スクリプト・バッチ処理（変更あり）

```python
from repom.database import _db_manager

# ✅ 新しい方法: _db_manager を使用
with _db_manager.get_sync_session() as session:
    repo = ItemRepository(session)
    item = repo.dict_save(data)
    session.commit()

# または Transaction 付き（自動コミット）
with _db_manager.get_sync_transaction() as session:
    repo = ItemRepository(session)
    item = repo.dict_save(data)
    # 自動コミット
```

### 非同期版

```python
from repom.database import _db_manager

# ✅ 新しい方法: _db_manager を使用
async with _db_manager.get_async_session() as session:
    repo = ItemRepository(session)
    item = await repo.dict_save(data)
    await session.commit()

# または Transaction 付き（自動コミット）
async with _db_manager.get_async_transaction() as session:
    repo = ItemRepository(session)
    item = await repo.dict_save(data)
    # 自動コミット
```

---

## ❌ 動作しなくなったパターン

```python
# ❌ これは TypeError になります
from repom.database import get_db_session

with get_db_session() as session:
    # TypeError: 'generator' object does not support the context manager protocol
    ...

# ❌ これも TypeError になります  
async with get_async_db_session() as session:
    # TypeError: 'async_generator' object does not support the asynchronous context manager protocol
    ...
```

---

## 🔄 移行ガイド

### パターン 1: FastAPI エンドポイント

**変更不要** - そのまま使えます！

```python
# ✅ 変更なし
@router.get("/items")
def list_items(session: Session = Depends(get_db_session)):
    return repo.find()
```

### パターン 2: with 文を使っている箇所

**変更必要** - `_db_manager` を使用

```python
# ❌ 旧コード
from repom.database import get_db_session

with get_db_session() as session:
    ...

# ✅ 新コード
from repom.database import _db_manager

with _db_manager.get_sync_session() as session:
    ...
```

### パターン 3: async with 文を使っている箇所

**変更必要** - `_db_manager` を使用

```python
# ❌ 旧コード
from repom.database import get_async_db_session

async with get_async_db_session() as session:
    ...

# ✅ 新コード
from repom.database import _db_manager

async with _db_manager.get_async_session() as session:
    ...
```

---

## 📊 使い分けガイド

| 用途 | 使用する関数 | 方法 |
|------|------------|------|
| FastAPI エンドポイント | `get_db_session()` | `Depends(get_db_session)` |
| FastAPI 非同期エンドポイント | `get_async_db_session()` | `Depends(get_async_db_session)` |
| CLI スクリプト（同期） | `_db_manager.get_sync_session()` | `with ... as session:` |
| CLI スクリプト（非同期） | `_db_manager.get_async_session()` | `async with ... as session:` |
| Transaction 必要（同期） | `_db_manager.get_sync_transaction()` | `with ... as session:` |
| Transaction 必要（非同期） | `_db_manager.get_async_transaction()` | `async with ... as session:` |

---

## 🎯 fast-domain での対応

fast-domain では、以下の **10箇所** を修正しました：

### 修正箇所（合計10箇所）

1. **src/fast_domain/dependencies.py** (3箇所)
   - L15: `from repom.database import _db_manager` のインポート追加
   - L248: `find_and_serialize()` - `with _db_manager.get_sync_session()`
   - L311: `async_find_and_serialize()` - `async with _db_manager.get_async_session()`

2. **src/fast_domain/decorators.py** (6箇所)
   - L21: `from repom.database import _db_manager` のインポート追加
   - L186: `_fetch_model_by_lookup_async()` - `async with _db_manager.get_async_session()`
   - L229: `_fetch_model_by_lookup()` - `with _db_manager.get_sync_session()`
   - L285: `list_endpoint` (async) - default_order_by handler
   - L322: `list_endpoint` (sync) - default_order_by handler
   - L466: `create_endpoint` (async) - pre_save_validator handler
   - L506: `create_endpoint` (sync) - pre_save_validator handler

3. **src/fast_domain/scripts/create_user.py** (1箇所)
   - L52-56: `create_admin_user()` - `with _db_manager.get_sync_session()`

4. **src/fast_domain/endpoints/update.py / delete.py** (暗黙セッション修正)
   - `session=None` の場合でも `_db_manager` でセッションを開いたまま保存/削除を実行
   - `update_endpoint` / `delete_endpoint` が暗黙セッションでも動作するように回帰テストを追加

### FastAPI Depends は影響なし

fast-domain のデコレータは FastAPI の `Depends(get_db_session)` を使用しているため、**ユーザーコードの変更は不要**です。

```python
# ✅ これは変更なしで動作します
@router.post("/tasks", response_model=CreateResponse)
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    pass
```

---

## 🔍 技術的な背景

### なぜ変更されたのか？

repom v2.0 では、セッション管理を2つの用途に明確に分離しました：

1. **FastAPI Depends 用**: `get_db_session()` / `get_async_db_session()`
   - 純粋な generator 関数
   - FastAPI が自動的に `next()` を呼び出す

2. **with 文用**: `_db_manager.get_sync_session()` / `_db_manager.get_async_session()`
   - context manager として動作
   - `__enter__` / `__exit__` プロトコルをサポート

### 旧実装との違い

**旧実装（repom v1.x）**:
```python
@contextmanager
def get_db_session():
    # with 文と Depends の両方で使える
    ...
```

**新実装（repom v2.0+）**:
```python
def get_db_session():
    # Depends 専用（with 文では使えない）
    session = _db_manager.get_sync_session()
    yield session

# with 文用は別に用意
class DatabaseManager:
    @contextmanager
    def get_sync_session(self):
        # with 文専用
        ...
```

---

## 📖 関連ドキュメント

- [repom - Repository Session Patterns Guide](../../submod/repom/docs/guides/repository/repository_session_patterns.md)
- [fast-domain - Migration Guide](./migration_repom_database.md)
- [fast-domain - FastAPI Integration Guide](./fastapi_integration.md)

---

**作成日**: 2025-01-18  
**最終更新**: 2025-01-18  
**対応バージョン**: repom v2.0+, fast-domain v2.0+  
**修正箇所**: 合計10箇所（dependencies.py x3, decorators.py x6, create_user.py x1）
