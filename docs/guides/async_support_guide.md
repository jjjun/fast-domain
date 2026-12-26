# Async Support Guide

**目的**: fast-domain の非同期サポートを理解し、repom の AsyncBaseRepository と統合する

**対象読者**: FastAPI で非同期エンドポイントを実装する開発者

---

## 📚 目次

1. [はじめに](#はじめに)
2. [基本的な使い方](#基本的な使い方)
3. [デコレータの非同期対応](#デコレータの非同期対応)
4. [find_and_serialize の非同期版](#find_and_serialize-の非同期版)
5. [repom AsyncBaseRepository との統合](#repom-asyncbaserepository-との統合)
6. [ベストプラクティス](#ベストプラクティス)
7. [トラブルシューティング](#トラブルシューティング)

---

## はじめに

### fast-domain の非同期サポート

現行の fast-domain では、全ての CRUD デコレータが
**同期・非同期を自動判定**します。

**主な特徴:**
- ✅ 単一のデコレータで同期・非同期両対応
- ✅ 既存の同期コードは変更不要（破壊的変更なし）
- ✅ 関数を `async def` にするだけで非同期版が使える
- ✅ repom の `AsyncBaseRepository` と完全統合

### 対応デコレータ

| デコレータ | 同期版 | 非同期版 |
|-----------|--------|---------|
| `list_endpoint` | ✅ | ✅ |
| `read_endpoint` | ✅ | ✅ |
| `create_endpoint` | ✅ | ✅ |
| `update_endpoint` | ✅ | ✅ |
| `delete_endpoint` | ✅ | ✅ |

---

## 基本的な使い方

### 同期版（既存コード）

```python
from fastapi import APIRouter, Depends
from fast_domain.endpoints import create_endpoint
from fast_domain.schemas import GenericCreateResponse
from your_project.repositories import TaskRepository  # BaseRepository

router = APIRouter()

@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):  # 普通の def
    pass
```

### 非同期版（async def にするだけ）

```python
from fastapi import APIRouter, Depends
from fast_domain.endpoints import create_endpoint
from fast_domain.schemas import GenericCreateResponse
from your_project.repositories import TaskRepository  # AsyncBaseRepository

router = APIRouter()

@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
async def create_task(payload: TaskCreate):  # async def
    pass
```

**変更点は `async def` だけ！**

---

## デコレータの非同期対応

### ランタイム判定の仕組み

デコレータは `inspect.iscoroutinefunction()` で関数の型を判定し、適切なラッパーを返します。
次のコードは、この仕組みを示すために簡略化したもので、実際の実装そのものではありません。

```python
# 簡略化したコード
def create_endpoint(repository_class, ...):
    def decorator(func):
        def sync_handler(original_sig, args, kwargs):
            session = kwargs.get("session")  # 省略可能
            ...  # repo.dict_save(...) を同期で呼ぶ

        async def async_handler(original_sig, args, kwargs):
            session = kwargs.get("session")  # 省略可能
            ...  # await repo.dict_save(...) を呼ぶ

        return _decorate_endpoint(
            func, sync_handler=sync_handler, async_handler=async_handler
        )
    return decorator


def _decorate_endpoint(func, *, sync_handler, async_handler):
    original_sig = inspect.signature(func)

    if inspect.iscoroutinefunction(func):
        # 関数が async def のときは、非同期のラッパーを返す
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            return await async_handler(original_sig, args, kwargs)
        return async_wrapper

    # 関数が普通の def のときは、同期のラッパーを返す
    @wraps(func)
    def sync_wrapper(*args, **kwargs):
        return sync_handler(original_sig, args, kwargs)
    return sync_wrapper
```

実際の判定は `src/fast_domain/endpoints/base.py` の `_decorate_endpoint` にあり、CRUD デコレータは
すべてこの関数を使います。各デコレータ（たとえば `src/fast_domain/endpoints/create.py` の
`create_endpoint`）は、同期用と非同期用の handler を `_decorate_endpoint` に渡します。リポジトリは
`repom.repositories.create_repository_instance(repository_class, session)` で作ります。

> **session は省略可能:** デコレータは `kwargs.get("session")` で session を読み、
> エンドポイントが `session` 引数を宣言していない場合でも動作します。書き込み系
> （`create_endpoint` など）は、`session` が渡されなければ内部の transaction
> （`get_reusable_sync_transaction()` / 非同期は `get_reusable_async_transaction()`）で実行します。
> `session` が渡された場合はその session で処理し、成功後に `commit` します
> （`src/fast_domain/endpoints/base.py` の `_run_write_operation_sync` /
> `_run_write_operation_async`）。`session` 引数を持たないエンドポイントの書き込みが、テストで
> fixture の `db_test` / `async_db_test` によって rollback される条件は、
> [Testing README の「Session-less decorator endpoints」](./testing/README.md#session-less-decorator-endpoints) を
> 参照してください。

### 全デコレータ共通の動作

| 操作 | 同期版 | 非同期版 |
|------|--------|---------|
| リポジトリメソッド | `repo.find()` | `await repo.find()` |
| 保存 | `repo.dict_save()` | `await repo.dict_save()` |
| 更新 | `repo.save()` | `await repo.save()` |
| 削除 | `repo.remove()` | `await repo.remove()` |
| 取得 | `repo.get_by()` | `await repo.get_by()` |

### 各デコレータの使用例

#### list_endpoint

```python
from fastapi import APIRouter, Depends
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import list_endpoint
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse
from your_project.filters import TaskFilterParams
from your_project.repositories import TaskRepository

router = APIRouter()

# 同期版
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository, default_order_by="created_at:desc")
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass

# 非同期版
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository, default_order_by="created_at:desc")
async def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

#### create_endpoint

```python
from fastapi import APIRouter, Depends
from fast_domain.endpoints import create_endpoint
from fast_domain.schemas import GenericCreateResponse
from repom.database import get_async_db_session, get_db_session
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from your_project.repositories import TaskRepository
from your_project.schemas import TaskCreate

router = APIRouter()

# 同期版
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(
    payload: TaskCreate,
    session: Session = Depends(get_db_session),
):
    pass

# 非同期版
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, unique_fields=["title"])
async def create_task(
    payload: TaskCreate,
    session: AsyncSession = Depends(get_async_db_session),
):
    pass
```

#### update_endpoint

```python
# 同期版
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, array_fields=["tags"])
def update_task(task_id: int, payload: TaskUpdate):
    pass

# 非同期版
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, array_fields=["tags"])
async def update_task(task_id: int, payload: TaskUpdate):
    pass
```

---

## find_and_serialize の非同期版

### async_find_and_serialize

`find_and_serialize` に加えて、`async_find_and_serialize` が追加されました。

#### 同期版

```python
from fastapi import APIRouter, Depends
from fast_domain.dependencies import find_and_serialize, pagination_params
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse
from your_project.filters import TaskFilterParams
from your_project.repositories import TaskRepository

router = APIRouter()

@router.get("/tasks", response_model=GenericListResponse[dict])
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    return find_and_serialize(
        TaskRepository,
        filter_params,
        pagination,
        order_params,
        include_count=True,
    )
```

#### 非同期版

```python
from fastapi import APIRouter, Depends
from fast_domain.dependencies import async_find_and_serialize, pagination_params
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse
from your_project.filters import TaskFilterParams
from your_project.repositories import TaskRepository

router = APIRouter()

@router.get("/tasks", response_model=GenericListResponse[dict])
async def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    return await async_find_and_serialize(
        TaskRepository,
        filter_params,
        pagination,
        order_params,
        include_count=True,
    )
```

### 関数の比較

| 項目 | find_and_serialize | async_find_and_serialize |
|------|-------------------|-------------------------|
| 定義 | `def` | `async def` |
| 呼び出し | `find_and_serialize(...)` | `await async_find_and_serialize(...)` |
| Repository | `BaseRepository` | `AsyncBaseRepository` |
| count | `repo.count_by_params()` | `await repo.count_by_params()` |
| find | `repo.find()` | `await repo.find()` |

---

## repom AsyncBaseRepository との統合

### AsyncBaseRepository の基本

現行の repom は `AsyncBaseRepository` を提供しています。

詳細は `submod/repom/docs/guides/repository/async_repository_guide.md`（`submod/repom` が存在する場合） を参照してください。

### リポジトリの定義

#### 同期版

```python
from repom import BaseRepository
from your_project.models import Task

class TaskRepository(BaseRepository[Task]):
    pass
```

#### 非同期版

```python
from repom import AsyncBaseRepository
from your_project.models import Task

class TaskRepository(AsyncBaseRepository[Task]):
    pass
```

### Session の取得

#### 同期版

```python
from fastapi import Depends
from repom.database import get_db_session
from sqlalchemy.orm import Session

@router.get("/tasks")
def read_tasks(session: Session = Depends(get_db_session)):
    repo = TaskRepository(session=session)
    tasks = repo.find(limit=10)  # 同期
    return tasks
```

#### 非同期版

```python
from fastapi import Depends
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

@router.get("/tasks")
async def read_tasks(session: AsyncSession = Depends(get_async_db_session)):
    repo = TaskRepository(session=session)
    tasks = await repo.find(limit=10)  # await
    return tasks
```

> **書き込みルートでの注意:** `get_async_db_session` はスコープ既定のまま使うと、
> レスポンス送信後の依存終了時にコミットされる。手書きの非同期書き込みルートは、
> エンドポイントまたはサービス内で明示的に `await session.commit()` するか、
> `Depends(get_async_db_session, scope="function")` を使うこと。
> `assets_api_client` テストの override はコミットしないため、統合テストでは
> コミット漏れを検知できない。コミットの有無はユニットテストで assert する。

### FastAPI Users との統合

FastAPI Users（pyproject の pin は `>=15.0.4,<16`）は完全に非同期なので、`AsyncBaseRepository` を使います。

```python
from fastapi_users.db import SQLAlchemyUserDatabase
from sqlalchemy.ext.asyncio import AsyncSession

async def get_user_db(session: AsyncSession = Depends(get_async_db_session)):
    yield SQLAlchemyUserDatabase(session, User)

# 認証が有効な fast-domain では自動的に非同期を使用
from fast_domain.testing import create_db_test_users

async def setup_test_users(async_db_test: AsyncSession):
    users = await create_db_test_users(async_db_test, count=5)
    return users
```

---

## ベストプラクティス

### ✅ DO: 関数の型で判断

```python
# Good: async def なら AsyncBaseRepository を使う
@router.post("/tasks")
@create_endpoint(TaskRepository)  # AsyncBaseRepository
async def create_task(payload: TaskCreate):
    pass

# Good: 普通の def なら BaseRepository を使う
@router.post("/tasks")
@create_endpoint(TaskRepository)  # BaseRepository
def create_task(payload: TaskCreate):
    pass
```

### ✅ DO: Session 型と Repository 型を一致させる

```python
# Good: AsyncSession + AsyncBaseRepository
async def endpoint(session: AsyncSession = Depends(get_async_db_session)):
    repo = TaskRepository(session=session)  # AsyncBaseRepository
    await repo.find(limit=10)

# Good: Session + BaseRepository
def endpoint(session: Session = Depends(get_db_session)):
    repo = TaskRepository(session=session)  # BaseRepository
    repo.find(limit=10)
```

### ❌ DON'T: Session 型と Repository 型を混在させない

```python
# Bad: AsyncSession + BaseRepository (実行時エラー)
async def endpoint(session: AsyncSession = Depends(get_async_db_session)):
    repo = TaskRepository(session=session)  # BaseRepository (同期版)
    repo.find(limit=10)  # エラー: async session では動作しない

# Bad: Session + AsyncBaseRepository (実行時エラー)
def endpoint(session: Session = Depends(get_db_session)):
    repo = TaskRepository(session=session)  # AsyncBaseRepository (非同期版)
    await repo.find(limit=10)  # エラー: async def の外で await できない
```

### ✅ DO: デコレータは自動判定に任せる

```python
# Good: デコレータは同じまま、関数の型だけ変える
@router.post("/tasks")
@create_endpoint(TaskRepository)  # 同じデコレータ
async def create_task(payload: TaskCreate):  # async def に変更
    pass
```

### ✅ DO: 段階的な移行

既存の同期コードを非同期に移行する場合、エンドポイントごとに段階的に移行できます：

```python
# Step 1: 既存の同期エンドポイント
@router.get("/tasks")
@list_endpoint(TaskRepository)  # BaseRepository
def read_tasks(...):
    pass

# Step 2: 新しいエンドポイントから非同期に
@router.post("/tasks")
@create_endpoint(TaskRepository)  # AsyncBaseRepository
async def create_task(...):
    pass

# Step 3: 徐々に既存エンドポイントも移行
@router.get("/tasks")
@list_endpoint(TaskRepository)  # AsyncBaseRepository に変更
async def read_tasks(...):  # async def に変更
    pass
```

### ✅ DO: テストコードも統一

```python
# Good: 同期テスト
def test_create_task(db_test, api_client):
    response = api_client.post("/tasks", json={"title": "Test"})
    assert response.status_code == 200

# Good: 非同期テスト（async_db_test + httpx.AsyncClient）
import httpx
from repom.database import get_async_db_session
from fast_domain import create_app
from your_project.api.tasks import router

async def test_create_task(async_db_test):
    app = create_app(routers=[router])

    async def override_get_async_db_session():
        yield async_db_test

    app.dependency_overrides[get_async_db_session] = override_get_async_db_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post("/tasks", json={"title": "Test"})
    assert response.status_code == 200
```

上の 2 つの例は、`create_endpoint` を使ったルートが `@router.post(...)` に `status_code` を
指定していない場合です。このとき、作成に成功したレスポンスのステータスコードは 200 です。

非同期テストの例は、エンドポイントが `session: AsyncSession = Depends(get_async_db_session)` を
宣言している場合の書き方で、dependency override によって fixture の session をデコレータに渡します。
`session` 引数を持たないエンドポイントでは、この override は要りません。テストが `async_db_test` を
要求していれば、書き込みはテストの終了時に rollback されます。rollback される条件は
[Testing README の「Session-less decorator endpoints」](./testing/README.md#session-less-decorator-endpoints) を
参照してください。

`async_api_client` という fixture はありません。この repo が実際に使っている async テストの
パターンは次の 2 つです:

- `httpx.ASGITransport(app=app)` + `httpx.AsyncClient`
  （例: `tests/integration_tests/invoke/test_invoke_routes.py` の
  `test_post_invoke_tasks_run_sync_does_not_block_concurrent_requests`）
- 同期の `TestClient` に `get_async_db_session` の dependency override で `async_db_test` を
  差し込む（例: `tests/integration_tests/assets/conftest.py` の `assets_api_client`、
  `tests/conftest.py` の repo-local fixture `auth_client_factory_async`。詳細は
  [testing/async_testing.md](./testing/async_testing.md)）

---

## トラブルシューティング

### 問題 1: エラーメッセージに `'coroutine' object` が出る

**症状:** メッセージは、使ったデコレータやメソッドによって変わります。たとえば次のようになります。

```
# list_endpoint
TypeError: 'coroutine' object is not iterable

# read_endpoint / create_endpoint / delete_endpoint
AttributeError: 'coroutine' object has no attribute 'to_dict'

# 手書きのコードで、リポジトリメソッドの戻り値に添字を使った場合
TypeError: 'coroutine' object is not subscriptable
```

あわせて、`RuntimeWarning: coroutine 'AsyncBaseRepository.find' was never awaited` のような警告が出ます。

**原因:** 同期関数（普通の `def`）で `AsyncBaseRepository` を使っている。非同期のリポジトリメソッドは
コルーチンを返しますが、同期のラッパーはそれを `await` しません。

**解決策:** 関数を `async def` に変更

```python
# Before
@router.get("/tasks")
@list_endpoint(TaskRepository)  # AsyncBaseRepository
def read_tasks(...):  # 普通の def
    pass

# After
@router.get("/tasks")
@list_endpoint(TaskRepository)  # AsyncBaseRepository
async def read_tasks(...):  # async def
    pass
```

### 問題 2: `SyntaxError: 'await' outside async function`

**症状:**
```python
SyntaxError: 'await' outside async function
```

**原因:** 普通の関数内で `await` を使っている

**解決策:** 関数を `async def` に変更

```python
# Before
def endpoint():
    result = await repo.find(limit=10)  # エラー

# After
async def endpoint():
    result = await repo.find(limit=10)  # OK
```

### 問題 3: `database is locked`

**症状:**
```
sqlite3.OperationalError: database is locked
```

**原因:** 同期・非同期のセッションを混在させている

**解決策:** テストで同じセッション型を使う

```python
# Bad: 混在させている
async def test_task(async_db_test, db_test):
    await create_task(async_db_test)  # async
    task = get_task(db_test)  # sync - エラー

# Good: 統一している
async def test_task(async_db_test):
    await create_task(async_db_test)  # async
    task = await get_task(async_db_test)  # async
```

### 問題 4: `RuntimeWarning: coroutine was never awaited`

**症状:**
```
RuntimeWarning: coroutine 'AsyncMockMixin._execute_mock_call' was never awaited
```

**原因:** Mock を使ったテストで `await` を忘れている

**解決策:** Mock の戻り値に `await` を追加

```python
# Before
mock_repo.find.return_value = [task1, task2]
result = await endpoint()  # エラー

# After
mock_repo.find = AsyncMock(return_value=[task1, task2])
result = await endpoint()  # OK
```

### 問題 5: Repository と Session の型が一致しない

**症状:** メッセージは、呼んだメソッドによって変わります。たとえば次のようになります。

```
# find() / get_by()、list_endpoint / read_endpoint / update_endpoint / delete_endpoint
AttributeError: 'coroutine' object has no attribute 'scalars'

# async def のエンドポイントに付けた create_endpoint（Task はモデルのクラス名）
TypeError: object Task can't be used in 'await' expression
```

あわせて、`RuntimeWarning: coroutine 'AsyncSession.execute' was never awaited` のような警告が出ます。
メソッドによっては例外にならず、警告だけが出ます。たとえば `save()` では
`RuntimeWarning: coroutine 'AsyncSession.flush' was never awaited` だけが出ます。

**原因:** `AsyncSession` で `BaseRepository`（同期版）を使っている

**解決策:** Repository を `AsyncBaseRepository` に変更

```python
# Before
class TaskRepository(BaseRepository[Task]):  # 同期版
    pass

# After
class TaskRepository(AsyncBaseRepository[Task]):  # 非同期版
    pass
```

---

## まとめ

### キーポイント

1. **単一のデコレータ**: `@create_endpoint` などは同期・非同期両対応
2. **関数の型で判定**: `async def` かどうかで自動判定
3. **Repository の統一**: `async def` なら `AsyncBaseRepository`、普通の `def` なら `BaseRepository`
4. **Session の統一**: `AsyncSession` と `Session` を混在させない
5. **段階的移行**: エンドポイントごとに移行可能

### チェックリスト

- [ ] 関数を `async def` に変更した？
- [ ] Repository を `AsyncBaseRepository` に変更した？
- [ ] Session を `AsyncSession` に変更した？
- [ ] `await` を忘れていない？
- [ ] テストも非同期に統一した？

### 関連ドキュメント

- **[Decorators Guide](./decorators/README.md)**: デコレータの基本
- **`submod/repom/docs/guides/repository/async_repository_guide.md`（`submod/repom` が存在する場合）**: AsyncBaseRepository の詳細

---

## 🧠 設計背景 / 制約 / 代替案

このガイドは実装利用者向けですが、非同期対応の判断背景もここに集約します。

### 設計目標

- 既存の同期コードに破壊的変更を入れない
- 同期/非同期でデコレータを分岐させず、利用側の学習コストを増やさない
- ユーザーの変更を `async def` への変更だけに抑える

### 採用した方式（ランタイム判定）

`inspect.iscoroutinefunction()` でエンドポイント関数が `async def` かどうかを判定し、同期・非同期のラッパーを切り替えます。

- `async def` の場合: 非同期ラッパー（`await repo.*`）
- `def` の場合: 同期ラッパー（`repo.*`）

### 代替案と採否

#### A. 同期/非同期デコレータを分離

- 例: `list_endpoint` と `async_list_endpoint`
- 却下理由: API・実装・ドキュメントが二重化し、メンテナンスコストが高い

#### B. 完全非同期一本化

- 例: すべて `async def` 前提
- 却下理由: 既存同期実装への破壊的変更になり、移行コストが高い

#### C. ランタイム判定（採用）

- 単一デコレータを維持しつつ段階移行を可能にできる
- 既存コード互換性と将来拡張性のバランスが最もよい

### 制約

- Repository クラスの型（`BaseRepository` / `AsyncBaseRepository`）だけでは実行方式を決められない
- Python の `await` は `async def` 内でしか使えないため、最終的な実行方式は関数定義（`def` / `async def`）に従う必要がある
- FastAPI 自体も関数シグネチャと `async def` 判定を基準に実行モデルを決める

### 補足: `find_and_serialize` 分離の理由

`find_and_serialize` と `async_find_and_serialize` は意図的に分離されています。
単一関数を `async def` で統一すると、同期側でもコルーチン化され呼び出し側の負担が増えるためです。
