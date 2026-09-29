# read_endpoint - 単一アイテム取得デコレータ

単一アイテム取得エンドポイント用デコレータ。指定されたフィールドでレコードを検索し、404エラーを自動処理します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

**パラメータの宣言順序**: エンドポイント関数の **先頭のパラメータ** の値が `lookup_field` の検索値として使われます。
`Depends(...)` や `session` などは検索値より後ろに宣言してください（詳細は [README](./README.md#パラメータの宣言順序と予約名)）。

## 🚀 基本的な使用例

### シンプルな実装（0コード）

```python
from fastapi import APIRouter
from fast_domain.endpoints import read_endpoint
from fast_domain.schemas import GenericItemResponse

@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    """タスクを取得"""
    pass
```

### カスタムルックアップフィールド

ID以外のフィールドで検索する場合：

```python
@router.get("/tasks/by-key/{key}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="key")
def read_task_by_key(key: str):
    """キーでタスクを取得"""
    pass
```

```python
@router.get("/tasks/by-slug/{slug}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="slug")
def read_task_by_slug(slug: str):
    """スラッグでタスクを取得"""
    pass
```

## ⚡ 非同期サポート

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="id")  # BaseRepository
def read_task(task_id: int):
    """タスクを取得"""
    pass
```

### 非同期版

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="id")  # AsyncBaseRepository
async def read_task(task_id: int):  # async def に変更するだけ
    """タスクを取得"""
    pass
```

**変更点:**
- `def` → `async def`
- `BaseRepository` → `AsyncBaseRepository`
- デコレータは同じまま

詳細は [Async Support Guide](../async_support_guide.md) を参照してください。

## 🔄 カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_item_result` パラメータを受け取ることで、結果を加工できます：

### ⚠️ `_model` と関連（relationship）の読み取り

**内部セッションモード**（`session` パラメータなし）では、モデルを取得したセッションは
フックが呼ばれる **前に閉じられます**。`_item_result["_model"]` は detached なインスタンスなので、
取得済みのカラムは読めますが、未ロードの relationship を読むと `DetachedInstanceError` になります
（非同期版も同様で、非同期では lazy load 自体が使えません）。

フックで relationship を使う場合は、次のどちらかを選びます。

**1. eager loading（推奨）**: リポジトリの `default_options` に読み込みを指定する

```python
from repom import BaseRepository
from sqlalchemy.orm import selectinload

class TaskRepository(BaseRepository[Task]):
    # get_by() / find() の options 未指定時に適用される
    default_options = [
        selectinload(Task.comments),
        selectinload(Task.attachments),
    ]
```

**2. 外部セッションモード（同期のみ）**: `session` パラメータを宣言し、セッションを開いたままにする
（`get_db_session` は `repom.database` の関数。詳細は [create_endpoint](./create_endpoint.md#-セッション管理)）

```python
from fastapi import Depends
from repom.database import get_db_session
from sqlalchemy.orm import Session

@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(
    task_id: int,
    session: Session = Depends(get_db_session),
    _item_result: dict = None,
):
    _item_result["item"]["comment_count"] = len(_item_result["_model"].comments)
    return _item_result
```

以降の例で `model.comments` などを読んでいる箇所は、`TaskRepository` に上記の `default_options`
（または外部セッション）が設定されている前提です。

### 追加情報の付与

```python
@router.get("/tasks/{task_id}/with_stats", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)  # default_options で comments / attachments を eager load 済み
def read_task_with_stats(
    task_id: int,
    _item_result: dict = None,
):
    """統計情報付きでタスクを取得"""
    # 元のモデルを取得
    model = _item_result["_model"]
    
    # 統計情報を追加
    _item_result["item"]["statistics"] = {
        "total_comments": len(model.comments),
        "total_attachments": len(model.attachments),
        "completion_rate": calculate_completion_rate(model),
    }
    
    return _item_result
```

### フィールドの変換

```python
@router.get("/tasks/{task_id}/formatted", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task_formatted(
    task_id: int,
    _item_result: dict = None,
):
    """フォーマット済みでタスクを取得"""
    item = _item_result["item"]
    
    # 日付のフォーマット
    item["created_at_formatted"] = format_date(item["created_at"])
    item["updated_at_formatted"] = format_date(item["updated_at"])
    
    # ステータスの表示名
    item["status_display"] = {
        "pending": "未着手",
        "in_progress": "進行中",
        "completed": "完了"
    }.get(item["status"], item["status"])
    
    return _item_result
```

### 条件付き情報の追加

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(
    task_id: int,
    include_details: bool = False,
    _item_result: dict = None,
):
    """タスクを取得（詳細情報はオプション）"""
    if not include_details:
        # 詳細情報を除外
        _item_result["item"].pop("internal_notes", None)
        _item_result["item"].pop("debug_info", None)
    else:
        # 詳細情報を追加（モデルの lazy load ではなく ID で別途取得する）
        _item_result["item"]["related_tasks"] = fetch_related_tasks(task_id)
    
    return _item_result
```

## 📤 結果の構造

### デフォルトの結果

```python
{
    "item": {
        "id": 1,
        "title": "Sample Task",
        "status": "pending",
        "description": "Task description",
        "created_at": "2025-11-17T10:00:00",
        "updated_at": "2025-11-17T10:00:00",
        ...
    }
}
```

### カスタム処理後の結果

```python
{
    "item": {
        "id": 1,
        "title": "Sample Task",
        "status": "pending",
        # カスタムフィールド
        "statistics": {
            "total_comments": 5,
            "total_attachments": 3
        },
        "formatted_date": "2025年11月17日",
        ...
    }
}
```

### `_model` フィールド

カスタム処理で使用する元のSQLAlchemyモデル：

```python
{
    "item": {...},
    "_model": <Task object>  # 元のモデル（最終結果からは削除される）
}
```

**注意**: `_model` は最終レスポンスからは削除されます。後処理でのみ使用できます。

## 🚨 エラーハンドリング

### 自動的に処理されるエラー

#### 404 Not Found

レコードが見つからない場合、自動的に404エラーを返します：

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int):
    pass
# レコードが存在しない場合:
# HTTPException(status_code=404, detail="Task not found")
```

#### 400 Bad Request

先頭のパラメータの値が `None` で、ルックアップ値が渡されていない場合：

```python
# 先頭のパラメータが Optional で、値なしで呼ばれた場合
@router.get("/tasks", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int | None = None):
    pass
# GET /tasks の場合（先頭のパラメータの値が None）:
# HTTPException(status_code=400, detail="Lookup value not provided")
```

検索値は **先頭のパラメータ** に宣言する必要があります。先頭に別のパラメータを置くと、その値が検索値として使われます。値が `None` でなければ `400` にはなりません：

```python
# ❌ 悪い例: 先頭が検索値ではない
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(include_details: bool = False, task_id: int = 0):
    pass
# GET /tasks/1 の場合:
# 先頭の include_details=False（None ではない）が検索値になり、
# lookup_field == False で検索するため、400 ではなく
# HTTPException(status_code=404, detail="Task not found") になる
# （意図した id=1 のレコードは返らない）
```

パスパラメータ自体が欠けたリクエスト（`GET /tasks/`）は、デコレータではなく FastAPI のルーティングが処理します。

## 💡 ベストプラクティス

### 1. 適切なルックアップフィールドの選択

```python
# ✅ 良い例: ID（数値）を使用
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    pass

# ✅ 良い例: ユニークなキー（文字列）を使用
@read_endpoint(TaskRepository, lookup_field="slug")
def read_task_by_slug(slug: str):
    pass

# ❌ 悪い例: ユニークでないフィールドを使用
@read_endpoint(TaskRepository, lookup_field="status")  # 複数のレコードが該当する可能性
```

### 2. レスポンスモデルを必ず指定

```python
# ✅ 必須: OpenAPI仕様が正確になる
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int):
    pass
```

### 3. カスタム処理は最小限に

```python
# ❌ 悪い例: 重い処理を実行
@read_endpoint(TaskRepository)
def read_task(task_id: int, _item_result: dict = None):
    model = _item_result["_model"]
    # N+1クエリ問題を引き起こす（内部セッションでは DetachedInstanceError にもなる）
    for related in model.related_items:
        related.fetch_all_details()
    return _item_result

# ✅ 良い例: eager load 済みの関連から必要な情報のみ追加
#    （TaskRepository.default_options = [selectinload(Task.related_items)]）
@read_endpoint(TaskRepository)
def read_task(task_id: int, _item_result: dict = None):
    model = _item_result["_model"]
    _item_result["item"]["related_count"] = len(model.related_items)
    return _item_result
```

### 4. パスパラメータの命名規則

```python
# ✅ 良い例: 一貫した命名
@router.get("/tasks/{task_id}")
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    pass

# ✅ 良い例: ルックアップフィールドに合わせた命名
@router.get("/tasks/by-key/{key}")
@read_endpoint(TaskRepository, lookup_field="key")
def read_task_by_key(key: str):
    pass
```

## 🎯 実装例

### 基本的な実装

```python
from fastapi import APIRouter
from fast_domain.endpoints import read_endpoint
from fast_domain.schemas import GenericItemResponse
from src.repositories.task_repository import TaskRepository

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.get("/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    """
    タスクを取得
    
    - **task_id**: タスクID
    """
    pass
```

### 複数のルックアップ方法

```python
# IDで取得
@router.get("/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    """タスクを ID で取得"""
    pass

# キーで取得
@router.get("/by-key/{key}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="key")
def read_task_by_key(key: str):
    """タスクを キー で取得"""
    pass

# スラッグで取得
@router.get("/by-slug/{slug}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="slug")
def read_task_by_slug(slug: str):
    """タスクを スラッグ で取得"""
    pass
```

### カスタム処理の実装

```python
# TaskRepository.default_options で comments / attachments / related_tasks /
# updated_by_user を eager load している前提
@router.get("/{task_id}/full", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository, lookup_field="id")
def read_task_full(
    task_id: int,
    _item_result: dict = None,
):
    """
    タスクを取得（全情報付き）
    
    追加情報:
    - 統計情報
    - 関連タスク数
    - 最終更新者情報
    """
    model = _item_result["_model"]
    item = _item_result["item"]
    
    # 統計情報
    item["statistics"] = {
        "comments_count": len(model.comments),
        "attachments_count": len(model.attachments),
    }
    
    # 関連情報
    item["related_tasks_count"] = len(model.related_tasks)
    
    # 最終更新者
    if model.updated_by_user:
        item["updated_by_name"] = model.updated_by_user.name
    
    return _item_result
```

## 🔗 関連ドキュメント

- [README](./README.md) - デコレータ概要とOptional Result Pattern
- [list_endpoint](./list_endpoint.md) - リスト取得
- [update_endpoint](./update_endpoint.md) - 更新

---

**最終更新**: 2025-11-17  
**バージョン**: 1.0
