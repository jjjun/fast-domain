# CRUD Endpoint Decorators - Complete Guide

## 📖 目次

- [概要](#概要)
- [クイックスタート](#クイックスタート)
- [各デコレータの詳細](#各デコレータの詳細)
  - [list_endpoint](#list_endpoint---リスト取得)
  - [read_endpoint](#read_endpoint---単一アイテム取得)
  - [create_endpoint](#create_endpoint---作成)
  - [update_endpoint](#update_endpoint---更新)
  - [delete_endpoint](#delete_endpoint---削除)
- [Optional Result Pattern](#optional-result-pattern)
- [技術的背景](#技術的背景)
- [ベストプラクティス](#ベストプラクティス)
- [完全な実装例](#完全な実装例)

---

## 概要

`decorators.py` は FastAPI の CRUD エンドポイントを **0コード（または最小限のコード）** で実装できるデコレータ群を提供します。

### 🎯 主な特徴

- ✅ **ボイラープレートコードの削減**: データ取得、バリデーション、レスポンス整形を自動化
- ✅ **一貫性のある実装**: 全エンドポイントで統一されたパターン
- ✅ **柔軟性**: Optional Result Pattern で必要な時だけカスタマイズ可能
- ✅ **エラーハンドリング**: 404, 400 などの HTTP エラーを自動処理
- ✅ **repom 統合**: BaseRepository と完全統合

### 提供されるデコレータ

| デコレータ | 用途 | HTTP メソッド |
|-----------|------|--------------|
| `list_endpoint` | リスト取得（ページネーション、フィルタ、ソート） | GET |
| `read_endpoint` | 単一アイテム取得 | GET |
| `create_endpoint` | 新規作成 | POST |
| `update_endpoint` | 更新 | PUT / PATCH |
| `delete_endpoint` | 削除 | DELETE |

---

## クイックスタート

### 最小限の実装例

```python
from fastapi import APIRouter, Depends
from fast_domain.decorators import (
    list_endpoint,
    read_endpoint,
    create_endpoint,
    update_endpoint,
    delete_endpoint,
)
from fast_domain.dependencies import (
    ListResponse,
    ItemResponse,
    CreateResponse,
    UpdateResponse,
    DeleteResponse,
    pagination_params,
    order_by_params,
)

# モデルとリポジトリ（repom ベース）
from your_project.models import Task
from your_project.repositories import TaskRepository
from your_project.schemas import TaskCreate, TaskUpdate, TaskFilterParams

router = APIRouter()

# リスト取得（0コード）
@router.get("/tasks", response_model=ListResponse)
@list_endpoint(TaskRepository, default_order_by="created_at:desc")
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(),
):
    pass

# 単一アイテム取得（0コード）
@router.get("/tasks/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    pass

# 作成（0コード）
@router.post("/tasks", response_model=CreateResponse)
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(payload: TaskCreate):
    pass

# 更新（0コード）
@router.put("/tasks/{task_id}", response_model=UpdateResponse)
@update_endpoint(TaskRepository, array_fields=["tags"])
def update_task(task_id: int, payload: TaskUpdate):
    pass

# 削除（0コード）
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    pass
```

**実装コード量**: 各エンドポイント約5行（従来の1/5以下）

---

## 各デコレータの詳細

### list_endpoint - リスト取得

リスト取得エンドポイント用デコレータ。ページネーション、フィルタリング、ソート、カウント機能を自動処理します。

#### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス（例: `TaskRepository`） |
| `query_modifier` | `Callable` | `None` | クエリパラメータを修正する関数 |
| `include_count` | `bool` | `False` | 総件数を含めるか |
| `default_order_by` | `str` | `None` | デフォルトソート順（例: `"created_at:desc"`） |

#### 基本的な使用例

```python
@router.get("/tasks", response_model=ListResponse)
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(),
):
    pass
```

#### デフォルトソート順の指定

```python
@router.get("/tasks", response_model=ListResponse)
@list_endpoint(
    TaskRepository,
    default_order_by="created_at:desc",
    include_count=True
)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(),
):
    pass
```

#### カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_list_result` パラメータを受け取ることで、結果を加工できます：

```python
@router.get("/tasks/with_summary", response_model=ListResponse)
@list_endpoint(TaskRepository)
def read_tasks_with_summary(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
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

#### 結果の構造

```python
{
    "items": [...],      # シリアライズされたアイテムのリスト
    "total": 100,        # 総件数（include_count=True の場合）
    "count": 10          # 現在のページのアイテム数
}
```

---

### read_endpoint - 単一アイテム取得

単一アイテム取得エンドポイント用デコレータ。指定されたフィールドでレコードを検索し、404エラーを自動処理します。

#### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

#### 基本的な使用例

```python
@router.get("/tasks/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    pass
```

#### カスタムルックアップフィールド

```python
@router.get("/tasks/by-key/{key}", response_model=ItemResponse)
@read_endpoint(TaskRepository, lookup_field="key")
def read_task_by_key(key: str):
    pass
```

#### カスタム後処理（Optional Result Pattern）

```python
@router.get("/tasks/{task_id}/with_stats", response_model=ItemResponse)
@read_endpoint(TaskRepository)
def read_task_with_stats(
    task_id: int,
    _item_result: dict = None,
):
    # 統計情報を追加
    model = _item_result["_model"]
    _item_result["item"]["statistics"] = {
        "total_comments": len(model.comments),
        "total_attachments": len(model.attachments),
    }
    return _item_result
```

#### 結果の構造

```python
{
    "item": {...},        # シリアライズされたアイテム
    "_model": <Model>     # 元のSQLAlchemyモデル（後処理用、最終結果からは削除される）
}
```

---

### create_endpoint - 作成

作成エンドポイント用デコレータ。データ保存、ユニーク制約違反の処理、カスタムバリデーションを自動化します。

#### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `unique_fields` | `List[str]` | `None` | ユニーク制約フィールド（エラーメッセージ改善用） |
| `pre_save_validator` | `Callable` | `None` | 保存前カスタムバリデーション関数 |

#### 基本的な使用例

```python
@router.post("/tasks", response_model=CreateResponse)
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    pass
```

#### ユニークフィールド指定

IntegrityErrorが発生した際、より明確なエラーメッセージを返します：

```python
@router.post("/tasks", response_model=CreateResponse)
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(payload: TaskCreate):
    pass
```

エラーメッセージ例：
- `unique_fields` あり: `"Task with this title already exists"`
- `unique_fields` なし: `"Duplicate task detected"`

#### 保存前カスタムバリデーション

```python
def validate_task_name(payload: TaskCreate, repo: TaskRepository):
    """名前の重複をチェック"""
    existing = repo.get_by("name", payload.name, single=True)
    if existing:
        raise HTTPException(status_code=400, detail="Task with this name already exists")

@router.post("/tasks", response_model=CreateResponse)
@create_endpoint(TaskRepository, pre_save_validator=validate_task_name)
def create_task(payload: TaskCreate):
    pass
```

#### カスタム後処理（Optional Result Pattern）

```python
@router.post("/tasks", response_model=CreateResponse)
@create_endpoint(TaskRepository)
def create_task(
    payload: TaskCreate,
    _created_result: dict = None,
):
    # 作成後の追加処理
    task = _created_result["_model"]
    # 例: 通知を送信
    send_notification(f"New task created: {task.title}")
    
    return _created_result
```

#### 結果の構造

```python
{
    "item": {...},        # 作成されたアイテム
    "_model": <Model>     # 元のSQLAlchemyモデル（後処理用、最終結果からは削除される）
}
```

---

### update_endpoint - 更新

更新エンドポイント用デコレータ。レコード検索、フィールド更新、配列フィールド処理、カスタムバリデーションを自動化します。

#### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |
| `array_fields` | `Iterable[str]` | `None` | 配列として扱うフィールド（完全置換） |
| `exclude_fields` | `Iterable[str]` | `None` | 更新から除外するフィールド |
| `pre_save_validator` | `Callable` | `None` | 保存前カスタムバリデーション関数 |

#### 基本的な使用例

```python
@router.put("/tasks/{task_id}", response_model=UpdateResponse)
@router.patch("/tasks/{task_id}", response_model=UpdateResponse)
@update_endpoint(TaskRepository, lookup_field="id")
def update_task(
    task_id: int,
    payload: TaskUpdate,
):
    pass
```

#### 配列フィールドの処理

配列フィールドは、部分更新ではなく完全置換されます：

```python
@router.put("/tasks/{task_id}", response_model=UpdateResponse)
@update_endpoint(
    TaskRepository,
    lookup_field="id",
    array_fields=["tags", "assignees"]
)
def update_task(
    task_id: int,
    payload: TaskUpdate,
):
    pass
```

#### 保存前カスタムバリデーション

```python
def validate_task_update(model, model_update, repo):
    """更新内容のバリデーション"""
    if model_update.status == "completed" and not model.description:
        raise HTTPException(status_code=400, detail="Description is required for completed tasks")

@router.put("/tasks/{task_id}", response_model=UpdateResponse)
@update_endpoint(
    TaskRepository,
    pre_save_validator=validate_task_update
)
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

#### カスタム後処理（Optional Result Pattern）

```python
@router.put("/tasks/{task_id}", response_model=UpdateResponse)
@update_endpoint(TaskRepository)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    _updated_result: dict = None,
):
    # 更新後の追加処理
    _updated_result["item"]["updated_by"] = "current_user"
    return _updated_result
```

#### 結果の構造

```python
{
    "item": {...}         # 更新されたアイテム（_modelは含まれない）
}
```

---

### delete_endpoint - 削除

削除エンドポイント用デコレータ。レコード検索、削除、成功レスポンス生成を自動化します。

#### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

#### 基本的な使用例

```python
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    pass
```

#### カスタムルックアップフィールド

```python
@router.delete("/tasks/by-key/{key}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="key")
def delete_task_by_key(key: str):
    pass
```

#### カスタム後処理（Optional Result Pattern）

削除後のクリーンアップ処理などを実装できます：

```python
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_with_cleanup(
    task_id: int,
    _deleted_result: dict = None,
):
    # 削除後の追加処理（例: 関連ファイルの削除）
    task = _deleted_result["_model"]
    cleanup_task_files(task.id)
    
    return _deleted_result
```

#### 結果の構造

```python
{
    "item": {...},        # 削除されたアイテム（監査/復元用）
    "_model": <Model>,    # 元のSQLAlchemyモデル（後処理用、最終結果からは削除される）
    "success": True,
    "message": "Task deleted successfully"
}
```

---

## Optional Result Pattern

全てのCRUDデコレータは「Optional Result Pattern」をサポートしています。

### パターンの仕組み

#### パターン 1: パラメータなし（80%のケース）
エンドポイント関数で `pass` を使用：

```python
@router.get("/tasks/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository)
def read_task(task_id: int):
    pass  # デコレータが全ての処理を実行
```

- ✅ デコレータが全ての処理を実行
- ✅ 標準的な結果を返す
- ✅ コード量最小

#### パターン 2: パラメータあり（20%のケース）
結果パラメータ（`_list_result`, `_item_result` など）を受け取る：

```python
@router.get("/tasks/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository)
def read_task(
    task_id: int,
    _item_result: dict = None,
):
    # 特殊な処理
    _item_result["item"]["extra_field"] = "custom_value"
    return _item_result
```

- ✅ デコレータが結果を注入
- ✅ 関数内でカスタマイズ可能
- ✅ カスタム結果を返すか、`None` を返してデフォルト結果を使用

### 結果パラメータ名

| デコレータ | パラメータ名 | 型 |
|-----------|-------------|-----|
| `list_endpoint` | `_list_result` | `dict` |
| `read_endpoint` | `_item_result` | `dict` |
| `create_endpoint` | `_created_result` | `dict` |
| `update_endpoint` | `_updated_result` | `dict` |
| `delete_endpoint` | `_deleted_result` | `dict` |

### パラメータの扱い

これらのパラメータは**FastAPIのシグネチャから隠されています**：
- ✅ Pydanticバリデーションエラー（先頭アンダースコア）を回避
- ✅ デコレータが実行時に注入
- ✅ IDEの警告は無視しても安全

### 例：条件付き後処理

```python
@router.get("/tasks/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository)
def read_task(
    task_id: int,
    include_details: bool = False,
    _item_result: dict = None,
):
    if not include_details:
        # 詳細情報を除外
        _item_result["item"].pop("internal_notes", None)
        _item_result["item"].pop("debug_info", None)
    
    return _item_result
```

---

## 技術的背景

### Signature Modification Pattern

このデコレータは `wrapper.__signature__` を変更して、結果パラメータ（`_updated_result` など）をFastAPIのパラメータ検査から隠します。

#### 問題の背景

FastAPI で PUT/PATCH エンドポイントを実装する際、以下の問題が発生します：

1. **FastAPI のパラメータ検出**: FastAPI は `inspect.signature()` を使ってエンドポイント関数のパラメータを解析
2. **PUT/PATCH のボディ解釈**: PUT/PATCH リクエストでは、デフォルト値を持つパラメータをリクエストボディのフィールドと解釈
3. **Pydantic の制約**: Pydantic は先頭にアンダースコアを持つフィールド名を拒否

```python
# これはエラーになる
@router.put("/tasks/{task_id}")
def update_task(task_id: int, payload: TaskUpdate, _result: dict = None):
    pass
# NameError: Fields must not use names with leading underscores
```

#### 解決策

```python
def _hide_parameter_from_signature(
    func: Callable,
    param_name: str,
    wrapper: Callable | None = None
) -> inspect.Signature:
    """Hide a parameter from function signature for FastAPI inspection."""
    sig = inspect.signature(func)
    new_params = [
        param for name, param in sig.parameters.items()
        if name != param_name
    ]
    new_sig = sig.replace(parameters=new_params)
    
    # Modify func signature (for FastAPI via __wrapped__)
    func.__signature__ = new_sig
    
    # Also modify wrapper signature (safety + IDE compatibility)
    if wrapper is not None:
        wrapper.__signature__ = new_sig
    
    return sig  # Return original signature for parameter checking
```

#### 仕組み

1. **オリジナルのシグネチャを保存**: `sig = inspect.signature(func)`
2. **新しいシグネチャを作成**: 結果パラメータを除外したパラメータリストを作成
3. **シグネチャを上書き**: `wrapper.__signature__ = sig.replace(parameters=new_params)`
4. **実行時に注入**: デコレータ内で `kwargs['_updated_result'] = result` として注入

#### FastAPI の視点

- **FastAPI が見るもの**: 修正後のシグネチャ（結果パラメータなし）
- **実行時に起こること**: デコレータが結果パラメータを kwargs に追加して関数を呼び出す

#### GET リクエストでは問題なし

GET リクエスト（`@list_endpoint` デコレータ）では同じパターンが動作します：

```python
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    _list_result: dict = None,  # これは問題なく動作
):
    pass
```

**理由**: GET リクエストにはボディがないため、パラメータはクエリパラメータとして解釈され、Pydantic のバリデーションを通らない。

### 互換性と安定性

- ✅ **Python 標準機能**: `inspect.signature()` と `sig.replace()` は Python 3.3+ の標準機能
- ✅ **FastAPI 互換**: FastAPI は `inspect.signature()` に依存しているため、この手法は互換性が高い
- ✅ **将来性**: Python の `inspect` モジュールは安定した API で、破壊的変更は稀
- ⚠️ **非公式パターン**: FastAPI 公式ドキュメントには記載されていない手法

詳細: [Signature Modification Pattern](signature_modification_pattern.md)

---

## ベストプラクティス

### 1. 単純なケースは `pass` を使う

```python
@router.get("/tasks", response_model=ListResponse)
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(),
):
    pass  # デコレータが全て処理
```

### 2. カスタム処理が必要な場合のみ結果パラメータを使う

```python
@router.get("/tasks/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository)
def read_task(
    task_id: int,
    _item_result: dict = None,
):
    # 特殊な処理のみ記述
    _item_result["item"]["custom_field"] = calculate_something()
    return _item_result
```

### 3. pre_save_validatorは複雑な検証のみに使用

単純な検証はPydanticスキーマで行い、複雑な検証（データベースクエリが必要など）のみ `pre_save_validator` を使用します。

```python
# ❌ 悪い例: 単純な検証を pre_save_validator で実行
def validate_title(payload, repo):
    if not payload.title.strip():
        raise HTTPException(400, "Title cannot be empty")

# ✅ 良い例: Pydantic スキーマで検証
class TaskCreate(BaseModel):
    title: str
    
    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Title cannot be empty")
        return value.strip()

# ✅ 良い例: データベース検証は pre_save_validator で実行
def validate_unique_title(payload, repo):
    existing = repo.get_by("title", payload.title, single=True)
    if existing:
        raise HTTPException(400, "Task with this title already exists")
```

### 4. array_fieldsを適切に指定

配列フィールドを更新する場合は、必ず `array_fields` パラメータで指定してください。指定しないと、意図しない部分更新が発生する可能性があります。

```python
@router.put("/tasks/{task_id}", response_model=UpdateResponse)
@update_endpoint(
    TaskRepository,
    array_fields=["tags", "assignees"]  # 配列フィールドを明示
)
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

### 5. Response Modelを常に指定

```python
@router.get("/tasks", response_model=ListResponse)  # 必須
@list_endpoint(TaskRepository)
def read_tasks(...):
    pass
```

これにより、OpenAPI仕様が正確になり、クライアントコード生成が適切に行われます。

### 6. エラーハンドリングはデコレータに任せる

デコレータは以下のエラーを自動的に処理します：

- **404 Not Found**: レコードが見つからない場合（read, update, delete）
- **400 Bad Request**: 
  - ペイロード/ルックアップ値がない
  - ユニーク制約違反（create, update）
  - カスタムバリデーションエラー

カスタムエラーハンドリングが必要な場合のみ、`pre_save_validator` や結果パラメータを使用してください。

---

## 完全な実装例

### モデル定義（repom ベース）

```python
# src/models/task.py
from sqlalchemy import String, Text, Enum
from sqlalchemy.orm import Mapped, mapped_column
from typing import Optional
import enum
from repom.base_model import BaseModel

class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"

class Task(BaseModel):
    __tablename__ = "tasks"
    
    use_id = True
    use_created_at = True
    use_updated_at = True
    
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[TaskStatus] = mapped_column(Enum(TaskStatus), default=TaskStatus.PENDING)
    tags: Mapped[Optional[list]] = mapped_column(JSON, default=list)
```

### リポジトリ定義

```python
# src/repositories/task_repository.py
from repom.base_repository import BaseRepository
from src.models.task import Task

class TaskRepository(BaseRepository[Task]):
    pass
```

### スキーマ定義

```python
# src/schemas/task.py
from pydantic import BaseModel, field_validator
from typing import Optional, List
from src.models.task import TaskStatus

class TaskCreate(BaseModel):
    title: str
    description: Optional[str] = None
    status: TaskStatus = TaskStatus.PENDING
    tags: List[str] = []
    
    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Title cannot be empty")
        return value

class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[TaskStatus] = None
    tags: Optional[List[str]] = None
    
    @field_validator("title")
    @classmethod
    def validate_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Title cannot be empty")
        return value

class TaskFilterParams(BaseModel):
    status: Optional[TaskStatus] = None
    tag: Optional[str] = None
```

### ルーター定義

```python
# src/routes/task_routes.py
from fastapi import APIRouter, Depends
from fast_domain.decorators import (
    list_endpoint,
    read_endpoint,
    create_endpoint,
    update_endpoint,
    delete_endpoint,
)
from fast_domain.dependencies import (
    ListResponse,
    ItemResponse,
    CreateResponse,
    UpdateResponse,
    DeleteResponse,
    pagination_params,
    order_by_params,
)
from src.repositories.task_repository import TaskRepository
from src.schemas.task import TaskCreate, TaskUpdate, TaskFilterParams

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.get("", response_model=ListResponse)
@list_endpoint(TaskRepository, default_order_by="created_at:desc", include_count=True)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(),
):
    """タスク一覧を取得"""
    pass

@router.get("/{task_id}", response_model=ItemResponse)
@read_endpoint(TaskRepository, lookup_field="id")
def read_task(task_id: int):
    """タスクを取得"""
    pass

@router.post("", response_model=CreateResponse)
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass

@router.put("/{task_id}", response_model=UpdateResponse)
@update_endpoint(TaskRepository, array_fields=["tags"])
def update_task(task_id: int, payload: TaskUpdate):
    """タスクを更新"""
    pass

@router.delete("/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを削除"""
    pass
```

### アプリケーション統合

```python
# src/main.py
from fastapi import FastAPI
from src.routes.task_routes import router as task_router

app = FastAPI(title="Task Management API")

app.include_router(task_router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
```

---

## 関連ドキュメント

- **[Validator Mixin Pattern](patterns.md)**: Pydantic バリデーションの共有パターン
- **[Signature Modification Pattern](signature_modification_pattern.md)**: 技術的詳細
- **[repom README](../../submod/repom/README.md)**: BaseRepository と BaseModel の詳細

---

**最終更新**: 2025-11-17  
**バージョン**: 1.0
