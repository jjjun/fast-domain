# order_by / FilterParams の FastAPI 統合ガイド

**このドキュメントについて**: `fast_domain.repom` が提供する `build_order_by_query_depends()`
と `FilterParams.as_query_depends()` の使い方をまとめたガイドです。どちらも repom の
FastAPI-agnostic な introspection API（`get_order_by_columns` などの order_by ヘルパー、
`FilterParams` 本体）の上に、FastAPI の `Depends()` 連携を追加する薄いレイヤーです。

repom 側の一次資料:
- `submod/repom/docs/guides/repository/order_by_guide.md`（order_by の introspection API）
- `submod/repom/docs/guides/repository/repository_filter_params_guide.md`（`FilterParams` 本体、`find(params=...)` / `count_by_params()`）

`BaseRepository` が標準で提供するのは `find(params=...)` と `count_by_params(...)` です。
`find_by_params()` は標準メソッドではなく、リポジトリ側で任意に定義するカスタムメソッド名です
（[実装パターン](#実装パターンfilterparams--fastapi) 参照）。

---

## build_order_by_query_depends()

Repository 定義（`allowed_order_columns` / `default_order_by`）から OpenAPI enum を
生成する FastAPI dependency を構築します。

```python
from fastapi import Depends
from fast_domain.repom import build_order_by_query_depends

@router.get("/tasks")
def read_tasks(
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
):
    return order_params
```

返却値の形:

```python
{"order_by": "created_at:desc"}
```

内部的には repom の `get_order_by_values()` / `get_order_by_default_value()` を呼び出して
OpenAPI enum の選択肢とデフォルト値を組み立てます。仮想カラム（`virtual_order_columns`）
や `default_order_by` の canonical form ルールは repom 側の
[order_by ガイド](../../../submod/repom/docs/guides/repository/order_by_guide.md) を参照してください。

### description の指定

OpenAPI の `order_by` クエリパラメータの説明文は、キーワード専用引数 `description` で
差し替えられます。省略時は `Sort order for <Repository名>. Use canonical form 'column:asc'
or 'column:desc'.` になります。

```python
order_params: dict = Depends(
    build_order_by_query_depends(TaskRepository, description="並び順（例: created_at:desc）")
)
```

### デフォルト値と default_order_by の優先順位

`Repository.default_order_by` が設定されていると、その値が `order_by` クエリパラメータの
デフォルト値になります。クライアントが `order_by` を省略しても `order_params` には常に
Repository のデフォルト値が入るため、`@list_endpoint(..., default_order_by="...")` の
`default_order_by`（`order_params["order_by"]` が空のときだけ適用される）は **Repository
側に `default_order_by` がある限り使われません**。デコレータ側の値が効くのは、Repository に
`default_order_by` が無い（`order_params["order_by"]` が `None`）場合だけです。

| Repository の `default_order_by` | `order_by` 省略時の `order_params` | デコレータの `default_order_by` |
|---|---|---|
| あり（例: `"title:desc"`） | `{"order_by": "title:desc"}` | 無視される |
| なし | `{"order_by": None}` | 適用される |

`default_order_by` は `allowed_order_columns` に含まれるカラムの canonical form
（`column:asc` / `column:desc`）でなければならず、そうでない場合
`build_order_by_query_depends()` が `ValueError` を送出します。

---

## FilterParams.as_query_depends()

`fast_domain.repom.FilterParams` は repom の `FilterParams` を継承し、
`as_query_depends()` を使って FastAPI の `Depends()` と組み合わせられるようにします。

```python
from fastapi import APIRouter, Depends
from typing import Optional
from repom import BaseRepository
from fast_domain.repom import FilterParams
from your_project.models import Task

class TaskFilterParams(FilterParams):
    status: Optional[str] = None
    priority: Optional[str] = None

class TaskRepository(BaseRepository[Task]):
    # FilterParams のフィールド名 -> カラム
    field_to_column = {"status": Task.status, "priority": Task.priority}

router = APIRouter()

@router.get("/tasks")
def list_tasks(
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
    offset: int = 0,
    limit: int = 10,
):
    repo = TaskRepository()
    tasks = repo.find(params=filter_params, offset=offset, limit=limit)
    return [task.to_dict() for task in tasks]
```

`BaseRepository.find(params=...)` は `field_to_column`（または `_build_filters()` の上書き）で
`FilterParams` から WHERE 条件を組み立てます。値が `None` のフィールドは無視されますが、
値が `None` でないフィールドにマッピングが無い場合、デフォルトの `_build_filters()` は
`ValueError` を送出します。すべての検索フィールドをマッピングするか、独自の
`_build_filters()` で処理してください。`find(params=..., filters=...)` では両方の条件が AND
で結合されます。`limit` を渡さないと全件取得になり `RuntimeWarning` が出るため、公開
エンドポイントでは必ず `limit` を渡してください。

文字列の部分一致・前方一致は `contains_column()` / `prefix_column()`、範囲比較は
`gte_column()` / `gt_column()` / `lte_column()` / `lt_column()` を `field_to_column` に指定します。
`contains_column()` / `prefix_column()` の LIKE 値は最大 256 文字で、超えると `ValueError` に
なります。クエリ入力を早期に検証するため `Field(max_length=256)` の指定を推奨します。

**クエリ例**:
```
GET /tasks?status=active&priority=high
```

**`as_query_depends()` の役割**:
- `FilterParams` を FastAPI の Query パラメータに変換
- OpenAPI スキーマに自動反映
- 型チェックとバリデーション

### セキュリティ：除外フィールド

```python
class SecureFilterParams(FilterParams):
    # 公開フィールド
    status: Optional[str] = None

    # 除外フィールド（クエリパラメータから隠す）
    _excluded_from_query = {"internal_id", "secret_field"}
    internal_id: Optional[int] = None  # 除外される
    secret_field: Optional[str] = None  # 除外される
```

**動作**:
- `_excluded_from_query` に指定されたフィールドは `as_query_depends()` から除外
- プライベートフィールド（`_`で始まる）も自動的に除外

**ユースケース**:
- 内部でのみ使用するフィールド（管理者用フィルタなど）
- セキュリティ上公開すべきでないフィールド

### 実装パターン：FilterParams + FastAPI

```python
from fastapi import APIRouter, Depends
from pydantic import Field
from repom import BaseRepository
from repom.repositories import contains_column
from fast_domain.repom import FilterParams
from typing import Optional
from your_project.models import User

# FilterParams 定義
class UserFilterParams(FilterParams):
    name: Optional[str] = Field(default=None, max_length=256)
    email: Optional[str] = None
    is_active: Optional[bool] = None

# リポジトリ定義
class UserRepository(BaseRepository[User]):
    field_to_column = {
        "name": contains_column(User.name),
        "email": User.email,
        "is_active": User.is_active,
    }

# FastAPI エンドポイント
router = APIRouter()

@router.get("/users")
def list_users(
    filter_params: UserFilterParams = Depends(UserFilterParams.as_query_depends()),
    offset: int = 0,
    limit: int = 10
):
    repo = UserRepository()
    users = repo.find(params=filter_params, offset=offset, limit=limit)
    total = repo.count_by_params(filter_params)

    return {
        "items": [user.to_dict() for user in users],
        "total": total,
        "offset": offset,
        "limit": limit
    }
```

この例では `field_to_column` だけで、完全一致と部分一致の条件を定義しています。
`contains_column()` は SQLAlchemy の autoescape を有効にするため、入力値に含まれる `%` / `_`
は LIKE のワイルドカードではなくリテラルとして扱われます。独自の `_build_filters()` を
実装する場合も、`column.contains(value, autoescape=True)` のように escape を有効にしてください。

**クエリ例**:
```
GET /users?name=太郎&is_active=true&offset=0&limit=10
```

**OpenAPI スキーマ**:
- `name` (string, optional): 名前（部分一致）
- `email` (string, optional): メールアドレス（完全一致）
- `is_active` (boolean, optional): アクティブ状態
- `offset` (integer): ページネーションのオフセット
- `limit` (integer): 取得件数

---

## 一覧エンドポイントでの組み合わせ

`build_order_by_query_depends()` と `FilterParams.as_query_depends()` の戻り値は、
`fast_domain.dependencies` の helper にそのまま渡せます（`@list_endpoint` も内部で同じ
helper を使っています）。

```python
from fast_domain.dependencies import find_and_serialize, pagination_params

@router.get("/tasks")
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
# => {"total": 3, "items": [{...}, ...]}
```

| helper | 役割 |
|---|---|
| `MAX_PAGE_SIZE` | `BaseRepository.max_limit`（既定 1000）と同じ値。`pagination_params` の `limit` は `1` 以上 `MAX_PAGE_SIZE` 以下で、超えると 422 を返す（`repo.find()` の `ValueError` が 500 になるのを防ぐ）。`offset` は `0` 以上、`limit` の既定値は `10` |
| `pagination_params` | `offset` / `limit` の Query パラメータを検証して `{"offset": ..., "limit": ...}` を返す dependency |
| `find_and_serialize(...)` | `repo.find(params=filter_params, **pagination, **order_params)` を実行し `{"total", "items"}` を返す。`include_count=True`（または `total=` 指定）のときだけ `total` が入り、それ以外は `None`。非同期 Repository には `async_find_and_serialize(...)` を使う |
| `serialize_records(records, total=None, record_modifier=None)` | 各レコードを `to_dict()`（無ければ `dict(record)`）で変換して `{"total", "items"}` にまとめる。`record_modifier(data, record)` は各 dict をその場で書き換える。`records` が空のときも `total` 引数を保持し、未指定の場合は `0` を返す |

`find_and_serialize()` の詳細（同期/非同期の違いなど）は
[async_support_guide.md](../async_support_guide.md)、デコレータ経由の使い方は
[list_endpoint](../decorators/list_endpoint.md) を参照してください。

---

## 関連ドキュメント

- **repom bridge layer 概要**: [README.md](README.md)
- **BaseModelAuto ガイド**: [base_model_auto_guide.md](base_model_auto_guide.md)
- **FilterParams 本体・find(params=...)**: `submod/repom/docs/guides/repository/repository_filter_params_guide.md`
- **order_by introspection API**: `submod/repom/docs/guides/repository/order_by_guide.md`

---

### List-valued query filter limits

`FilterParams.as_query_depends()` limits list-valued query filters to 100 items by default. Override `_max_query_list_items` on a subclass to choose a different maximum:

```python
class SmallTaskFilterParams(FilterParams):
    _max_query_list_items = 25
```

A list field's `Field(max_length=...)` constraint takes precedence over this class default. The limit counts repeated values for that query parameter. Scalar query fields are unaffected.

**最終更新**: 2026-09-29
