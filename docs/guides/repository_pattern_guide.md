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
from repom import BaseRepository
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
# Pattern A: 通常利用では session をキーワードで渡す
repo = UserRepository(session=session)
```

### Pattern B（条件付き推奨パターン）

```python
from repom import BaseRepository
from myapp.models import User

class UserRepository(BaseRepository[User]):
    """Pattern B: 明示的な __init__"""
    def __init__(self, session=None):
        super().__init__(User, session)
        self.cache_enabled = True  # カスタム初期化
```

**特徴:**
- ✅ **カスタム初期化**: 追加の設定や処理が可能
- ⚠️ **単純な場合は非推奨**: カスタム初期化がないなら Pattern A を使う
- ⚠️ **冗長**: `User` を2回指定（Generic と __init__ で）

**インスタンス化:**
```python
# Pattern B: session のみを渡す
repo = UserRepository(session=session)
```

**Pattern B を使うべき場合:**
- カスタム設定が必要（キャッシュ、ロギング、検証ルール等）
- 複雑な初期化ロジック
- リポジトリ固有の状態管理

---

## fast-domain の対応

fast-domain は **Pattern A/B を自動検出**し、適切にインスタンス化します。

### 自動検出の仕組み

```python
# dependencies.py より
def is_pattern_a_repository(repository_class: type) -> bool:
    """Pattern A かどうかを判定"""
    from repom import BaseRepository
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

### Pattern A（シンプルなリポジトリ）

```python
# repositories.py
from repom import BaseRepository
from myapp.models import User

class UserRepository(BaseRepository[User]):
    pass  # __init__ なし

# routes.py
from fastapi import APIRouter, Depends
from fast_domain.endpoints import list_endpoint
from repom.database import get_db_session

router = APIRouter()

@router.get("/users")
@list_endpoint(UserRepository)  # ← Pattern A 自動対応
def read_users(
    session = Depends(get_db_session),  # ← セッションは Depends で取得
):
    pass  # fast-domain が自動的にリポジトリを作成
```

### Pattern B（カスタム初期化あり）

```python
# repositories.py
class UserRepository(BaseRepository[User]):
    def __init__(self, session=None):
        super().__init__(User, session)
        self.cache = {}  # カスタム設定
        self.enable_audit = True

# routes.py
@router.get("/users")
@list_endpoint(UserRepository)  # ← Pattern B も自動対応
def read_users(
    session = Depends(get_db_session),  # ← セッションの取得方法は同じ
):
    pass
```

**重要**: 
- エンドポイントでは `Depends(get_db_session)` でセッションを取得
- fast-domain が Pattern A/B を自動検出してリポジトリを作成
- Pattern の違いはリポジトリクラスの定義方法のみ（エンドポイントのコードは同じ）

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
    from repom import BaseRepository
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

**テストファイル**: `tests/integration_tests/test_repository_pattern_a.py`

**テスト内容**:
- Pattern A（`__init__` なし）でのリポジトリ作成と動作確認
- Pattern B（明示的な `__init__`）でのリポジトリ作成と動作確認
- `find_and_serialize()` / `list_endpoint()` での自動検出動作
- セッションの有無（`session=None` / `session=db_test`）での動作

---

## まとめ

**Pattern 選択ガイド:**

| 状況 | 推奨パターン |
|------|-------------|
| シンプルなリポジトリ | ✅ **Pattern A**（`__init__` なし） |
| カスタム初期化が必要 | ✅ **Pattern B**（`__init__` あり） |
| どちらでも動作 | ✅ fast-domain が自動検出 |

**重要ポイント:**

1. **Pattern A**: カスタム初期化が不要なら、こちらを使う（シンプル）
2. **Pattern B**: カスタム設定・複雑な初期化が必要なら、こちらを使う
3. **エンドポイント**: どちらのパターンでも `Depends(get_db_session)` でセッション取得
4. **混在OK**: プロジェクト内で両方のパターンを使っても問題なし

---

## 参考

- [repom Repository Guide](../../submod/repom/docs/guides/repository/README.md)
- [repom Session Patterns](../../submod/repom/docs/guides/repository/repository_session_patterns.md)
- [fast-domain Testing Guide](./testing/README.md)
- [fast-domain Decorators Guide](./decorators/README.md)

---

**最終更新:** 2025-12-25  
**対応バージョン:** fast-domain v2.0+
