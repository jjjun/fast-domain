# list_endpoint - リスト取得デコレータ

リスト取得エンドポイント用デコレータ。ページネーション、フィルタリング、ソート、カウント機能を自動処理します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス（例: `TaskRepository`） |
| `query_modifier` | `Callable` | `None` | `repo.find()` に渡すクエリパラメータ（`offset` / `limit` / `order_by` / `options` など）を書き換える関数（`query_params, repo` を受け取る） |
| `include_count` | `bool` | `False` | 総件数を含めるか（リクエストごとの上書きは後述） |
| `default_order_by` | `str` | `None` | リポジトリに `default_order_by` がない場合に使うデフォルトソート順（例: `"created_at:desc"`） |

リポジトリに `default_order_by` が設定されている場合、`build_order_by_query_depends()` がその値をクエリの既定値にするため、デコレータの値よりリポジトリ側の設定が優先されます。リクエストで `order_by` を指定した場合は、その指定が優先されます。デコレータの `default_order_by` は、リポジトリにもリクエストにもソート指定がない場合のフォールバックです。通常はリポジトリに設定してください。

### エンドポイント関数の引数

`list_endpoint` は引数を **名前** で受け取ります。

| 引数名 | 必須 | 内容 |
|-------|------|------|
| `pagination` | 必須 | `Depends(pagination_params)` の戻り値（`offset` / `limit`） |
| `order_params` | 必須 | `Depends(build_order_by_query_depends(Repository))` の戻り値（`order_by`） |
| `filter_params` | 任意 | `FilterParams` のインスタンス。省略すると絞り込みなし |
| `session` | 任意 | 外部セッションモード（[README](./README.md) 参照） |
| `include_count` | 任意 | 総件数を含めるかのリクエストごとの上書き |

`pagination` または `order_params` を省略すると、装飾時に `TypeError` になります。エラーメッセージに不足している引数名が表示されます。

## 🚀 基本的な使用例

### シンプルな実装（0コード）

```python
from fastapi import APIRouter, Depends
from fast_domain.endpoints import list_endpoint
from fast_domain.dependencies import pagination_params
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse

@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

### デフォルトソート順の指定

```python
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(
    TaskRepository,
    default_order_by="created_at:desc",  # リポジトリに default_order_by がない場合のフォールバック
    include_count=True                    # 総件数を含める
)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

## ⚡ 非同期サポート

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版

```python
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)  # BaseRepository
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

### 非同期版

```python
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)  # AsyncBaseRepository
async def read_tasks(  # async def に変更するだけ
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

**変更点:**
- `def` → `async def`
- `BaseRepository` → `AsyncBaseRepository`
- デコレータは同じまま

詳細は [Async Support Guide](../async_support_guide.md) を参照してください。

## 🔄 カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_list_result` パラメータを受け取ることで、結果を加工できます：

### 追加情報の付与

FastAPI は戻り値を `response_model` に通してからレスポンスにします。`response_model` が宣言していない
トップレベルのキーは、レスポンスから取り除かれます。`GenericListResponse` が宣言しているのは `items` と
`total` だけなので、`_list_result` にトップレベルのキーを足す場合は、そのキーを宣言したレスポンスモデルを
`response_model` に指定します。

```python
class TaskListWithSummaryResponse(GenericListResponse[dict]):
    summary: dict[str, int]

@router.get("/tasks/with_summary", response_model=TaskListWithSummaryResponse)
@list_endpoint(TaskRepository)
def read_tasks_with_summary(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
    _list_result: dict = None,
):
    # 追加の集計情報を付与
    _list_result["summary"] = {
        "completed": sum(1 for item in _list_result["items"] if item["status"] == "completed"),
        "pending": sum(1 for item in _list_result["items"] if item["status"] == "pending"),
    }
    return _list_result
```

`response_model=GenericListResponse[dict]` のままだと、この `summary` はレスポンスに含まれません。
各アイテムの中に足したキーは、`items` の要素の型が `dict` なのでそのまま残ります（次の例）。

### 各アイテムの後処理

```python
@router.get("/tasks/enriched", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks_enriched(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
    _list_result: dict = None,
):
    # 各アイテムに追加処理
    for item in _list_result["items"]:
        item["display_name"] = f"[{item['status']}] {item['title']}"
        item["formatted_date"] = format_date(item["created_at"])

    return _list_result
```

## 📤 結果の構造

```python
{
    "items": [
        {
            "id": 1,
            "title": "Task 1",
            "status": "pending",
            "created_at": "2025-11-17T10:00:00",
            ...
        },
        ...
    ],
    "total": 100  # 総件数（include_count=True の場合のみ。False のときは null、結果が 0 件のときは 0）
}
```

## 🔧 高度な使用例

### クエリ修正関数の使用

`query_modifier` は `pagination` と `order_params` を合成した `query_params`（`offset` / `limit` / `order_by`）を
`repo.find()` へ渡す前に **その場で書き換える** 関数です（戻り値は使われません）。

```python
from sqlalchemy.orm import selectinload

def modify_task_query(query_params: dict, repo: TaskRepository):
    """クエリパラメータを修正する"""
    # 例: 関連を eager load し、1 ページの件数を 50 件までに制限
    query_params["options"] = [selectinload(Task.comments)]
    query_params["limit"] = min(query_params["limit"], 50)

@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository, query_modifier=modify_task_query)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

**注意**: `repo.find()` は `offset` / `limit` / `order_by` / `options` / `apply_order_by` のほか、`filters` と `include_deleted` も受け取ります。`query_modifier` で `filters` または `include_deleted` を設定すると、取得アイテムと `include_count=True` の `total` の両方に同じ条件が適用されます。これら以外の未対応キー（例: `query_params["archived"] = False`）は無視され、絞り込みにはなりません。絞り込みは次節の `filter_params`（`FilterParams` と `field_to_column`）で行います。

### フィルタパラメータの定義

フィルタは **`fast_domain.repom.FilterParams` のサブクラス** と、リポジトリの **`field_to_column`** の組み合わせで実現します。

```python
from enum import Enum
from typing import Optional

from pydantic import Field

from repom import BaseRepository
from repom.repositories import contains_column

from fast_domain.repom import FilterParams

class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"

class TaskFilterParams(FilterParams):
    status: Optional[TaskStatus] = None
    tag: Optional[str] = Field(None, max_length=256)
    assigned_to: Optional[int] = None

class TaskRepository(BaseRepository[Task]):
    # FilterParams のフィールド名 -> カラム
    field_to_column = {
        "status": Task.status,
        "tag": contains_column(Task.tag),  # 部分一致（LIKE）
        "assigned_to": Task.assigned_to,
    }
```

- エンドポイントでは `Depends(TaskFilterParams.as_query_depends())` で受け取ります（クエリ文字列がそのままフィルタになります）
- 素の Pydantic `BaseModel` を `Depends()` で受けても、非 `None` フィールドに対応する `field_to_column` がなく既定の `_build_filters()` を使うと `ValueError` になります
- `None` のフィールドは無視され、`str` は完全一致（`contains_column` / `prefix_column` で LIKE）、リスト値は `IN` になります。LIKE の値は最大 256 文字です。`Field(None, max_length=256)` を指定すると、上限を超えるクエリ値は `as_query_depends()` のバリデーションで `422` になります。上限を指定しない場合、repom は 256 文字を超える CONTAINS / PREFIX 値に `ValueError` を送出します。
- `include_count=True` の `total` も同じフィルタで数えられます
- 単純な範囲比較は `repom.repositories` の `gte_column` / `gt_column` / `lte_column` / `lt_column` を `field_to_column` に指定できます。OR などの複雑な条件は、リポジトリの `_build_filters()` をオーバーライドします
  （repom の `docs/guides/repository/repository_filter_params_guide.md`、`submod/repom` が存在する場合）
- fast-domain の汎用 list path（`src/fast_domain/dependencies.py`）は `repo.find(params=...)` を呼び出し、`include_count=True` の場合は `filter_params` と同じ `params` で総件数を数えます。`query_modifier` が `filters` または `include_deleted` を設定した場合はその条件も件数に適用し、それ以外の場合は `repo.count_by_params(...)` を呼び出します。未対応の非 `None` フィールドによる `ValueError` が表面化した場合は、各フィルタフィールドに `field_to_column` を設定するか、リポジトリの `_build_filters()` を上書きしてください。
- `as_query_depends()` 内の Pydantic バリデーションで値が不正と判定された場合は `422` を返します。

### リクエストごとの `include_count` 上書き

エンドポイント関数に `include_count` 引数を宣言すると、その値がデコレータの `include_count` 引数より優先されます。

```python
from fastapi import Query

@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)  # デコレータ側の既定は False
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    include_count: bool = Query(False, description="総件数を含める"),
):
    pass

# GET /tasks?include_count=true  -> "total" に総件数が入る
```

**注意**: 引数を宣言すると、リクエストで省略されても FastAPI が引数側の既定値を渡します。
そのためデコレータの `include_count=True` は無効になります（既定値を `True` にしたい場合は `Query(True)` と書きます）。

### ページネーションとソート

```python
# ページネーションパラメータ（fast_domain.dependencies.pagination_params で定義済み）
# - offset: スキップするアイテム数（デフォルト: 0）
# - limit: 取得するアイテム数（デフォルト: 10、上限は MAX_PAGE_SIZE。
#   repom の BaseRepository.max_limit のデフォルト値 1000 をミラーしており、
#   超過すると repo.find() まで到達せず 422 を返す）

# ソートパラメータ（fast_domain.repom.build_order_by_query_depends が生成）
# - order_by: ソート順（例: "created_at:desc", "title:asc"）。指定できる値はリポジトリごとに決まる
# - フォーマット: "フィールド名:asc/desc"

# クライアント側のリクエスト例:
# GET /tasks?offset=20&limit=10&order_by=created_at:desc&status=pending
```

## 💡 ベストプラクティス

### 1. 総件数は必要な場合のみ取得

```python
# ❌ 悪い例: 常に総件数を取得（パフォーマンス低下）
@list_endpoint(TaskRepository, include_count=True)

# ✅ 良い例: ページネーション情報が必要な場合のみ
@list_endpoint(TaskRepository, include_count=False)
```

### 2. デフォルトソート順を指定

```python
# ✅ 良い例: リポジトリに一貫したデフォルト順序を設定
class TaskRepository(BaseRepository[Task]):
    default_order_by = "created_at:desc"
```

### 3. 適切なフィルタパラメータの定義

```python
# ✅ 良い例: FilterParams + field_to_column で型安全なフィルタ
class TaskFilterParams(FilterParams):
    status: Optional[TaskStatus] = None  # 不正な値は 422
    tag: Optional[str] = None

class TaskRepository(BaseRepository[Task]):
    field_to_column = {"status": Task.status, "tag": Task.tag}

# ❌ 悪い例: BaseModel + Depends() だけ（未マッピングの非 None フィールドで ValueError）
class TaskFilterParams(BaseModel):
    status: Optional[TaskStatus] = None
```

### 4. レスポンスモデルを必ず指定

```python
# ✅ 必須: OpenAPI仕様が正確になる
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks(...):
    pass
```

## 🎯 実装例

### 完全な実装

```python
from fastapi import APIRouter, Depends
from fast_domain.endpoints import list_endpoint
from fast_domain.dependencies import pagination_params
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse
from src.repositories.task_repository import TaskRepository
from src.schemas.task import TaskFilterParams

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.get("", response_model=GenericListResponse[dict])
@list_endpoint(
    TaskRepository,
    default_order_by="created_at:desc",
    include_count=True
)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    """
    タスク一覧を取得

    - **offset**: スキップするアイテム数（デフォルト: 0）
    - **limit**: 取得するアイテム数（デフォルト: 10）
    - **order_by**: ソート順（例: "created_at:desc"）
    - **status**: ステータスフィルタ
    - **tag**: タグフィルタ
    """
    pass
```

## 🔗 関連ドキュメント

- [README](./README.md) - デコレータ概要とOptional Result Pattern
- [read_endpoint](./read_endpoint.md) - 単一アイテム取得
- [create_endpoint](./create_endpoint.md) - 作成
