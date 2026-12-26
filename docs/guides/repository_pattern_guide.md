# BaseRepository Pattern A/B Support Guide

> 📘 **このドキュメントは**: repom の BaseRepository Pattern A（推奨）と
> Pattern B（カスタム初期化が必要な場合）のサポートについて説明します

---

## 📋 目次

1. [概要](#概要)
2. [Pattern A vs Pattern B](#pattern-a-vs-pattern-b)
3. [fast-domain の対応](#fast-domain-の対応)
4. [使用例](#使用例)
5. [内部実装](#内部実装)
6. [テスト](#テスト)

---

## 概要

repom の `BaseRepository` には2つのパターンがあります：

- **Pattern A（推奨）**: `__init__` を定義せず、Generic から model を自動推論
- **Pattern B（条件付き推奨）**: カスタム初期化が必要な場合に、明示的な
  `__init__` で model を指定

現行の fast-domain は **両方のパターンをサポート**しています。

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

repom 側 (`repom.repositories`) で公開されている `create_repository_instance` を呼ぶだけで、 Pattern A/B が自動判定される (issue #135 で repom へ移管):

```python
from repom.repositories import (
    create_repository_instance,
    get_model_from_repository_class,
)

```

`is_pattern_a_repository` 相当の判定は repom の `_introspection.py` 内に
``_uses_framework_init`` として内部化されているため、 consumer 側で
`BaseRepository.__init__` を覗き込む必要はない。

### 対応箇所

fast-domain の以下の箇所で Pattern A/B を自動サポート：

1. **dependencies.py**
   - `find_and_serialize()` - ページネーション付きリスト取得
   - `async_find_and_serialize()` - 非同期版リスト取得

2. **endpoints/**（`src/fast_domain/endpoints/` パッケージ。`read.py` / `list.py` / `create.py` / `update.py` / `delete.py`）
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
    field_to_column = {"name": User.name}

# routes.py
from fastapi import APIRouter, Depends
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import list_endpoint
from fast_domain.repom import FilterParams, build_order_by_query_depends
from myapp.repositories import UserRepository
from repom.database import get_db_session
from sqlalchemy.orm import Session

class UserFilterParams(FilterParams):
    name: str | None = None

router = APIRouter()

@router.get("/users")
@list_endpoint(UserRepository)  # ← Pattern A 自動対応
def read_users(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(UserRepository)),
    filter_params: UserFilterParams = Depends(UserFilterParams.as_query_depends()),
    session: Session = Depends(get_db_session),
):
    pass  # fast-domain が自動的にリポジトリを作成
```

### Pattern B（カスタム初期化あり）

```python
# repositories.py
from repom import BaseRepository
from myapp.models import User

class UserRepository(BaseRepository[User]):
    field_to_column = {"name": User.name}

    def __init__(self, session=None):
        super().__init__(User, session)
        self.cache = {}  # カスタム設定
        self.enable_audit = True

# routes.py
from fastapi import APIRouter, Depends
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import list_endpoint
from fast_domain.repom import FilterParams, build_order_by_query_depends
from myapp.repositories import UserRepository
from repom.database import get_db_session
from sqlalchemy.orm import Session

class UserFilterParams(FilterParams):
    name: str | None = None

router = APIRouter()

@router.get("/users")
@list_endpoint(UserRepository)  # ← Pattern B も自動対応
def read_users(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(UserRepository)),
    filter_params: UserFilterParams = Depends(UserFilterParams.as_query_depends()),
    session: Session = Depends(get_db_session),
):
    pass
```

**重要**: 
- fast-domain が Pattern A/B を自動検出してリポジトリを作成
- Pattern の違いはリポジトリクラスの定義方法のみ（エンドポイントのコードは同じ）
- Pattern A/B のどちらを選ぶかは、デコレータのセッションモードとは関係がありません。上の 2 つの例は
  `session` 引数を宣言する外部セッションモードですが、`session` 引数を宣言しない内部セッションモードでも、
  どちらの Pattern のリポジトリも同じように使えます。2 つのセッションモードの説明は
  [Decorators Guide の「セッション管理」](./decorators/README.md#セッション管理) を参照してください。

---

## 内部実装

実装は repom 側 (`repom/repositories/_introspection.py`) にある。
仕組みの概要は以下の通り。

### 1. Model 抽出

`get_model_from_repository_class(repository_class)` が `__orig_bases__` を
辿り、 `BaseRepository[Model]` 形式の Generic パラメータから Model を取り出す。
取得できない場合は `TypeError` を投げる。

### 2. Pattern 判定 (内部)

repom の `_introspection.py` 内 ``_uses_framework_init`` が、
``repository_class.__init__`` が ``BaseRepository.__init__`` または
``AsyncBaseRepository.__init__`` と一致するかで Pattern A を判定する。
この関数は内部実装なので consumer が直接触る想定ではない。

### 3. インスタンス化

`create_repository_instance(repository_class, session)`:

- Pattern A: ``repository_class(model, session)`` で呼ぶ
- Pattern B: ``repository_class(session=session)`` で呼ぶ

同期 (`BaseRepository`) / 非同期 (`AsyncBaseRepository`) のどちらに対しても
同じ API で動作する。

### 4. Session 管理

repom は `repom.database` から session helper を提供しますが、endpoint でどの helper を
いつ使うかは fast-domain が管理します。

- `fast_domain.dependencies.find_and_serialize()` / `async_find_and_serialize()` は、
  明示 session が無い場合に `get_reusable_sync_session()` /
  `get_reusable_async_session()` を使って読み取り用 session を開きます。これらは commit しません。
- CRUD endpoint decorator は、endpoint が `session` を宣言していればその session を使います。
  書き込み時は成功後に commit します。
- session が渡されない書き込み endpoint は、`fast_domain.endpoints.base` の
  `get_reusable_sync_transaction()` / `get_reusable_async_transaction()` を使います。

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
3. **セッションモード**: Pattern A/B の選択とは独立している。どちらのパターンでも、内部セッションモードと
   外部セッションモードの両方を使える（[Decorators Guide の「セッション管理」](./decorators/README.md#セッション管理)）
4. **混在OK**: プロジェクト内で両方のパターンを使っても問題なし

---

## 参考

- repom Repository Guide: `submod/repom/docs/guides/repository/README.md`（`submod/repom` が存在する場合）
- repom Session Patterns: `submod/repom/docs/guides/repository/repository_session_patterns.md`（`submod/repom` が存在する場合）
- [fast-domain Testing Guide](./testing/README.md)
- [fast-domain Decorators Guide](./decorators/README.md)
