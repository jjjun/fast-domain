# list_endpoint - リスト取得デコレータ

リスト取得エンドポイント用デコレータ。ページネーション、フィルタリング、ソート、カウント機能を自動処理します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス（例: `TaskRepository`） |
| `query_modifier` | `Callable` | `None` | クエリパラメータを修正する関数（`query_params, repo` を受け取る） |
| `include_count` | `bool` | `False` | 総件数を含めるか |
| `default_order_by` | `str` | `None` | デフォルトソート順（例: `"created_at:desc"`） |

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
    filter_params: TaskFilterParams = Depends(),
):
    pass
```

### デフォルトソート順の指定

```python
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(
    TaskRepository,
    default_order_by="created_at:desc",  # 作成日時の降順
    include_count=True                    # 総件数を含める
)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(),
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
    filter_params: TaskFilterParams = Depends(),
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
    filter_params: TaskFilterParams = Depends(),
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

```python
@router.get("/tasks/with_summary", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks_with_summary(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(),
    _list_result: dict = None,
):
    # 追加の集計情報を付与
    _list_result["summary"] = {
        "completed": sum(1 for item in _list_result["items"] if item["status"] == "completed"),
        "pending": sum(1 for item in _list_result["items"] if item["status"] == "pending"),
    }
    return _list_result
```

### 各アイテムの後処理

```python
@router.get("/tasks/enriched", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks_enriched(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(),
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
    "total": 100  # 総件数（include_count=True の場合のみ）
}
```

## 🔧 高度な使用例

### クエリ修正関数の使用

```python
def modify_task_query(query_params: dict, repo: TaskRepository):
    """クエリパラメータを修正する"""
    # 例: デフォルトフィルタを追加
    if "archived" not in query_params:
        query_params["archived"] = False
    return query_params

@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository, query_modifier=modify_task_query)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(),
):
    pass
```

### フィルタパラメータの定義

```python
from pydantic import BaseModel
from typing import Optional
from enum import Enum

class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"

class TaskFilterParams(BaseModel):
    status: Optional[TaskStatus] = None
    tag: Optional[str] = None
    assigned_to: Optional[int] = None
    created_after: Optional[datetime] = None
```

### ページネーションとソート

```python
# ページネーションパラメータ（dependencies.py で定義済み）
# - offset: スキップするアイテム数（デフォルト: 0）
# - limit: 取得するアイテム数（デフォルト: 10、上限は MAX_PAGE_SIZE。
#   repom の BaseRepository.max_limit のデフォルト値 1000 をミラーしており、
#   超過すると repo.find() まで到達せず 422 を返す）

# ソートパラメータ（dependencies.py で定義済み）
# - order_by: ソート順（例: "created_at:desc", "title:asc"）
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
# ✅ 良い例: 一貫したデフォルト順序
@list_endpoint(TaskRepository, default_order_by="created_at:desc")
```

### 3. 適切なフィルタパラメータの定義

```python
# ✅ 良い例: Pydantic モデルで型安全なフィルタ
class TaskFilterParams(BaseModel):
    status: Optional[TaskStatus] = None
    tag: Optional[str] = None

    # バリデーションも追加可能
    @field_validator('tag')
    def validate_tag(cls, v):
        if v and len(v) < 2:
            raise ValueError('Tag must be at least 2 characters')
        return v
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
    filter_params: TaskFilterParams = Depends(),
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

---

**最終更新**: 2025-11-17
**バージョン**: 1.0
