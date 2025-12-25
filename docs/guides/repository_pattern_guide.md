# BaseRepository Pattern A/B Support Guide

> 📘 **このドキュメントは**: repom の BaseRepository Pattern A（推奨）と Pattern B（非推奨）のサポートについて説明します

---

## 📋 目次

1. [概要](#概要)
2. [Pattern A vs Pattern B](#pattern-a-vs-pattern-b)
3. [fast-domain の対応](#fast-domain-の対応)
4. [使用例](#使用例)
5. [内部実装](#内部実装)
6. [テスト](#テスト)
7. [移行ガイド](#移行ガイド)

---

## 概要

repom の `BaseRepository` には2つのパターンがあります：

- **Pattern A（推奨）**: `__init__` を定義せず、Generic から model を自動推論
- **Pattern B（非推奨）**: 明示的に `__init__` を定義して model を指定

fast-domain v2.0 以降、**両方のパターンを完全サポート**しています。

---

## Pattern A vs Pattern B

### Pattern A（推奨パターン）

```python
from repom.base_repository import BaseRepository
from myapp.models import User

class UserRepository(BaseRepository[User]):
    """Pattern A: __init__ を定義しない（推奨）"""
    pass  # __init__ なし
```

**特徴:**
- ✅ **シンプル**: `__init__` を書く必要がない
- ✅ **DRY**: `User` を1回だけ指定（Generic で）
- ✅ **repom 推奨**: 公式に推奨されているパターン
- ✅ **型安全**: Generic[User] で型推論が効く

**インスタンス化:**
```python
# Pattern A: model を明示的に渡す
repo = UserRepository(User, session)
```

### Pattern B（非推奨パターン）

```python
from repom.base_repository import BaseRepository
from myapp.models import User

class UserRepository(BaseRepository[User]):
    """Pattern B: 明示的な __init__（非推奨）"""
    def __init__(self, session=None):
        super().__init__(User, session)
```

**特徴:**
- ⚠️ **冗長**: `User` を2回指定（Generic と __init__ で）
- ⚠️ **保守性**: モデル変更時に2箇所修正が必要
- ⚠️ **非推奨**: repom では推奨されていない

**インスタンス化:**
```python
# Pattern B: session のみを渡す
repo = UserRepository(session=session)
```

---

## fast-domain の対応

fast-domain は **Pattern A/B を自動検出**し、適切にインスタンス化します。

### 自動検出の仕組み

```python
# dependencies.py より
def is_pattern_a_repository(repository_class: type) -> bool:
    """Pattern A かどうかを判定"""
    from repom.base_repository import BaseRepository
    return repository_class.__init__ is BaseRepository.__init__

def create_repository_instance(repository_class: type, session):
    """Pattern A/B を自動検出してインスタンス化"""
    if is_pattern_a_repository(repository_class):
        # Pattern A: model を Generic から取得
        model = get_model_from_repository_class(repository_class)
        return repository_class(model, session)
    else:
        # Pattern B: session のみを渡す
        return repository_class(session=session)
```

### 対応箇所

fast-domain の以下の箇所で Pattern A/B を自動サポート：

1. **dependencies.py**
   - `find_and_serialize()` - ページネーション付きリスト取得
   - `async_find_and_serialize()` - 非同期版リスト取得

2. **decorators.py**
   - `read_endpoint()` - 単一取得エンドポイント
   - `list_endpoint()` - リストエンドポイント
   - `create_endpoint()` - 作成エンドポイント
   - `update_endpoint()` - 更新エンドポイント
   - `delete_endpoint()` - 削除エンドポイント

---

## 使用例

### Pattern A を使う（推奨）

```python
# models.py
from repom.database import Base
from sqlalchemy import Column, Integer, String

class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    name = Column(String(100))
    email = Column(String(100), unique=True)


# repositories.py
from repom.base_repository import BaseRepository

class UserRepository(BaseRepository[User]):
    """Pattern A: __init__ なし"""
    pass


# routes.py
from fastapi import APIRouter, Depends
from fast_domain.decorators import list_endpoint, read_endpoint, create_endpoint
from fast_domain.dependencies import ListResponse, ItemResponse

router = APIRouter()

@router.get("/users", response_model=ListResponse)
@list_endpoint(UserRepository)  # ← Pattern A 自動対応
def read_users(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
):
    pass

@router.get("/users/{user_id}", response_model=ItemResponse)
@read_endpoint(UserRepository)  # ← Pattern A 自動対応
def read_user(user_id: int):
    pass
```

### Pattern B も動作する（互換性）

```python
# repositories.py
class UserRepository(BaseRepository[User]):
    """Pattern B: 明示的な __init__"""
    def __init__(self, session=None):
        super().__init__(User, session)


# routes.py
@router.get("/users", response_model=ListResponse)
@list_endpoint(UserRepository)  # ← Pattern B も自動対応
def read_users(...):
    pass
```

**fast-domain は両方のパターンを自動検出するため、コードを変更する必要はありません。**

---

## 内部実装

### 1. Model 抽出

```python
from typing import get_args

def get_model_from_repository_class(repository_class: type):
    """Generic[Model] から Model を抽出"""
    if hasattr(repository_class, '__orig_bases__'):
        for base in repository_class.__orig_bases__:
            args = get_args(base)
            if args:
                return args[0]  # BaseRepository[User] → User
    raise TypeError(f"Could not extract model from {repository_class.__name__}")
```

### 2. Pattern 判定

```python
def is_pattern_a_repository(repository_class: type) -> bool:
    """Pattern A かどうかを判定"""
    from repom.base_repository import BaseRepository
    # Pattern A: __init__ が親クラスのものをそのまま使っている
    # Pattern B: __init__ がサブクラスでオーバーライドされている
    return repository_class.__init__ is BaseRepository.__init__
```

### 3. インスタンス化

```python
def create_repository_instance(repository_class: type, session):
    """Pattern A/B を自動検出してインスタンス化"""
    if is_pattern_a_repository(repository_class):
        # Pattern A: repository_class(model, session)
        model = get_model_from_repository_class(repository_class)
        return repository_class(model, session)
    else:
        # Pattern B: repository_class(session=session)
        return repository_class(session=session)
```

### 4. Session 管理

```python
# session=None の場合は _db_manager を使用（with 文用）
from repom.database import _db_manager

if session is not None:
    repo = create_repository_instance(repository_class, session)
else:
    # FastAPI Depends 以外で with 文を使う場合は _db_manager
    with _db_manager.get_sync_session() as session:
        repo = create_repository_instance(repository_class, session)

# 注: FastAPI Depends では get_db_session() をそのまま使用可能
# @router.get("/items")
# def list_items(session: Session = Depends(get_db_session)):
#     ...
```

---

## テスト

Pattern A/B の動作を検証するテストがあります：

```python
# tests/integration_tests/test_repository_pattern_a.py

class TestItemRepositoryPatternA(BaseRepository[TestItemModel]):
    """Pattern A: __init__ なし"""
    pass

class TestItemRepositoryPatternB(BaseRepository[TestItemModel]):
    """Pattern B: 明示的な __init__"""
    def __init__(self, session=None):
        super().__init__(TestItemModel, session)

def test_pattern_a_works(db_test):
    """Pattern A が動作することを確認"""
    result = find_and_serialize(
        TestItemRepositoryPatternA,
        filter_params={},
        pagination={'page': 1, 'page_size': 10},
        order_params={},
        session=db_test
    )
    assert result is not None

def test_pattern_b_works(db_test):
    """Pattern B も動作することを確認"""
    result = find_and_serialize(
        TestItemRepositoryPatternB,
        filter_params={},
        pagination={'page': 1, 'page_size': 10},
        order_params={},
        session=None  # get_db_session() が自動使用される
    )
    assert result is not None
```

**テスト結果:**
```
✅ 249 passed, 10 skipped
✅ Pattern A/B 両方のテストが成功
```

---

## 移行ガイド

### Pattern B → Pattern A への移行

既存のコードを Pattern A に移行する場合：

#### Before（Pattern B）

```python
class UserRepository(BaseRepository[User]):
    def __init__(self, session=None):
        super().__init__(User, session)  # ← User を2回指定
```

#### After（Pattern A）

```python
class UserRepository(BaseRepository[User]):
    pass  # ← __init__ を削除するだけ
```

**移行手順:**

1. `__init__` メソッドを削除
2. テストを実行して確認
3. 完了！（fast-domain が自動対応）

**注意点:**

- ❌ カスタム初期化処理がある場合は Pattern B を維持
- ✅ シンプルな Repository は Pattern A に移行推奨

### 混在も可能

```python
# Pattern A と Pattern B を混在させても OK
class UserRepository(BaseRepository[User]):
    pass  # Pattern A

class ProductRepository(BaseRepository[Product]):
    def __init__(self, session=None):
        super().__init__(Product, session)  # Pattern B
        self.custom_setting = True  # カスタム初期化

# fast-domain は両方を自動検出して正しく動作
```

---

## まとめ

| 項目 | Pattern A | Pattern B |
|------|-----------|-----------|
| **推奨度** | ✅ 推奨 | ⚠️ 非推奨 |
| **__init__** | なし | あり |
| **Model 指定** | 1回（Generic） | 2回（Generic + __init__） |
| **コード量** | 少ない | やや多い |
| **保守性** | 高い | やや低い |
| **fast-domain 対応** | ✅ 完全対応 | ✅ 完全対応 |

**推奨事項:**

1. ✅ **新規コードは Pattern A を使用**
2. ✅ **既存コードも可能なら Pattern A に移行**
3. ✅ **カスタム初期化が必要な場合のみ Pattern B**
4. ✅ **fast-domain は両方を自動サポートするので混在OK**

---

## 参考

- [repom BaseRepository ドキュメント](../../submod/repom/docs/guides/)
- [fast-domain Testing Guide](./testing/README.md)
- [fast-domain Decorators Guide](./decorators/README.md)

---

**最終更新:** 2025-12-25  
**対応バージョン:** fast-domain v2.0+
