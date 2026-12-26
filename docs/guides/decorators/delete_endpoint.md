# delete_endpoint - 削除デコレータ

削除エンドポイント用デコレータ。レコード検索、削除、成功レスポンス生成を自動化します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

**パラメータの宣言順序**: エンドポイント関数の **先頭のパラメータ** の値が `lookup_field` の検索値として使われます。
先頭の値が `None` だと `400`（`Lookup value not provided`）になります。`Depends(...)` や `session` は
検索値より後ろに宣言してください（詳細は [README](./README.md#パラメータの宣言順序と予約名)）。

**削除方法**: `delete_endpoint` は常に `repo.remove()` による **物理削除** です。モデルが repom の
`SoftDeletableMixin` を持っていても論理削除にはなりません（論理削除は
[ソフトデリート](#1-ソフトデリート-vs-ハードデリート) を参照）。

## 🚀 基本的な使用例

### シンプルな実装（0コード）

```python
from fastapi import APIRouter
from fast_domain.endpoints import delete_endpoint
from fast_domain.schemas import GenericDeleteResponse

@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを削除"""
    pass
```

### カスタムルックアップフィールド

ID以外のフィールドで検索する場合：

```python
@router.delete("/tasks/by-key/{key}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="key")
def delete_task_by_key(key: str):
    """キーでタスクを削除"""
    pass
```

```python
@router.delete("/tasks/by-slug/{slug}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="slug")
def delete_task_by_slug(slug: str):
    """スラッグでタスクを削除"""
    pass
```

## ⚡ 非同期サポート

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")  # BaseRepository
def delete_task(task_id: int):
    """タスクを削除"""
    pass
```

### 非同期版

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")  # AsyncBaseRepository
async def delete_task(task_id: int):  # async def に変更するだけ
    """タスクを削除"""
    pass
```

**変更点:**
- `def` → `async def`
- `BaseRepository` → `AsyncBaseRepository`
- デコレータは同じまま

詳細は [Async Support Guide](../async_support_guide.md) を参照してください。

## 🧩 セッション管理

デコレータは2つのセッションモードをサポートします：

### 内部セッションモード（session パラメータなし）

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository)
def delete_task(task_id: int):
    pass
```

- デコレータが `get_reusable_sync_transaction()` / `get_reusable_async_transaction()` でセッションを自動管理
- **トランザクションは自動的に commit されます**
- セッションスコープはデコレータ内で完結
- エラー時は自動的に rollback

### 外部セッションモード（session パラメータあり）

```python
from fastapi import Depends
from repom.database import get_db_session
from sqlalchemy.orm import Session

@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository)
def delete_task(
    task_id: int,
    session: Session = Depends(get_db_session),
):
    pass
```

- FastAPI の依存注入で受け取ったセッションを使用
- `session` という名前のパラメータでだけ外部セッションモードになります（`db` など別名だと内部セッションモードのまま）
- `get_db_session` は `repom.database` の関数です（`fast_domain.dependencies` にはありません）。
  非同期エンドポイントでは `repom.database.get_async_db_session` と `AsyncSession` を使います
- デコレータが明示的に `commit()` を実行
- テストの `dependency override` と完全に互換
- 複数のデータベース操作をトランザクションでまとめる場合に有用

### 推奨事項

- **通常のエンドポイント**: 内部セッションモード（シンプル）
- **複雑なトランザクション**: 外部セッションモード（柔軟）
- **テスト**: 外部セッションモードのエンドポイントでは、`app.dependency_overrides[get_db_session]`
  （非同期エンドポイントでは `get_async_db_session`）を設定するか、`fast_domain.testing` の
  クライアントファクトリを使って、テスト用のセッションを渡します。内部セッションモードのエンドポイントには
  `session` パラメータがないため、この dependency override は効きません。内部セッションモードの書き込みは、
  `bind_global_manager=True` で作った `db_test`（非同期エンドポイントでは `async_db_test`）を要求した
  テストで rollback されます（[Testing Guide の「Session-less decorator endpoints」](../testing/README.md#session-less-decorator-endpoints) を参照）

## 🔄 カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_deleted_result` パラメータを受け取ることで、削除後の処理を追加できます：

- フックは `repo.remove()` の後、**commit の前**（同じトランザクション内）に呼ばれます。
  フックで例外を送出すると削除は rollback されます（[削除前の検証](#2-削除前の検証) に利用できます）
- `_deleted_result["_model"]` は削除したインスタンスです。セッションはまだ開いているため、
  カラムや relationship を読めます

### クリーンアップ処理

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_with_cleanup(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを削除（クリーンアップ付き）"""
    task = _deleted_result["_model"]
    
    # 関連ファイルの削除
    cleanup_task_files(task.id)
    
    # 関連データの削除
    delete_related_comments(task.id)
    delete_related_attachments(task.id)
    
    return _deleted_result
```

### 削除ログの記録

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_with_log(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを削除（ログ付き）"""
    task = _deleted_result["_model"]
    
    # 削除ログを記録
    log_deletion(
        resource_type="task",
        resource_id=task.id,
        resource_title=task.title,
        deleted_by=get_current_user_id(),
        deleted_at=datetime.now()
    )
    
    return _deleted_result
```

### 通知の送信

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_with_notification(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを削除（通知付き）"""
    task = _deleted_result["_model"]
    
    # 関係者に通知
    if task.assignees:
        send_notification(
            recipients=task.assignees,
            title="Task Deleted",
            message=f"Task '{task.title}' has been deleted"
        )
    
    return _deleted_result
```

## 📤 結果の構造

### デフォルトの結果

```python
{
    "item": {
        "id": 1,
        "title": "Deleted Task",
        "status": "completed",
        "description": "Task description",
        "created_at": "2025-11-17T10:00:00",
        "updated_at": "2025-11-17T10:30:00",
        ...
    },
    "success": True,
    "message": "Task deleted successfully"
}
```

**注意**: `item` はリスト形式ではなく、単一オブジェクトです（GenericDeleteResponseの仕様）。

### `_model` フィールド

カスタム処理で使用する元のSQLAlchemyモデル：

```python
{
    "item": {...},
    "_model": <Task object>,  # 元のモデル（最終結果からは削除される）
    "success": True,
    "message": "Task deleted successfully"
}
```

**注意**: `_model` は最終レスポンスからは削除されます。後処理でのみ使用できます。

## 🚨 エラーハンドリング

### 自動的に処理されるエラー

#### 404 Not Found

レコードが見つからない場合、自動的に404エラーを返します：

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository)
def delete_task(task_id: int):
    pass
# レコードが存在しない場合:
# HTTPException(status_code=404, detail="Task not found")
```

#### 400 Bad Request

パスの検索セグメントが欠けたリクエスト（例: `DELETE /tasks/`）は FastAPI のルーティングが処理し、通常は `404` になります。コレクションルートの有無によっては `307` または `405` になる場合もあります。デコレータが `400`（`Lookup value not provided`）を返すのは、先頭のルックアップ引数が Optional で、その値が `None` の場合です。Optional 引数の例は [read_endpoint の 400 の説明](./read_endpoint.md#400-bad-request) を参照してください。

## 💡 ベストプラクティス

### 1. ソフトデリート vs ハードデリート

```python
# ハードデリート（デフォルト）: delete_endpoint は行を物理削除する
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを完全に削除"""
    pass
```

`delete_endpoint` はフックが呼ばれる前に `repo.remove()` で行を削除するため、フックの中で
「フラグを立てて論理削除にする」ことはできません。論理削除は、モデルに repom の `SoftDeletableMixin` を付け、
リポジトリの `soft_delete()` を使う通常のエンドポイントとして実装します。

```python
from fastapi import HTTPException
from repom.mixins import SoftDeletableMixin
from repom.models.base_model import BaseModel

from fast_domain.schemas import GenericDeleteResponse

class Task(BaseModel, SoftDeletableMixin):  # deleted_at カラムが追加される
    ...

# ソフトデリート（deleted_at に削除日時を記録する）
@router.delete("/tasks/{task_id}/soft", response_model=GenericDeleteResponse[dict])
def soft_delete_task(task_id: int):
    """タスクを論理削除"""
    repo = TaskRepository()
    task = repo.get_by("id", task_id, single=True)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    repo.soft_delete(task_id)  # deleted_at を設定して commit する

    return {"item": task.to_dict(), "success": True, "message": "Task soft-deleted"}
```

- 論理削除済みのレコードは `get_by()` / `find()` の既定で除外されるため、`read_endpoint` / `update_endpoint` /
  `delete_endpoint` の検索でも見つからず `404` になります
- 復元は [復元機能の実装](#-復元機能の実装) を参照してください

### 2. 削除前の検証

カスタム処理で削除前の検証を行う：

```python
from fastapi import HTTPException

@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_with_validation(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを削除（検証付き）"""
    task = _deleted_result["_model"]
    
    # 削除前の検証
    if task.status == "in_progress":
        raise HTTPException(
            status_code=400,
            detail="Cannot delete task in progress"
        )
    
    if task.has_subtasks():
        raise HTTPException(
            status_code=400,
            detail="Cannot delete task with subtasks. Delete subtasks first."
        )
    
    return _deleted_result
```

### 3. 関連データのクリーンアップ

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_complete(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを削除（完全なクリーンアップ付き）"""
    task = _deleted_result["_model"]
    
    # 1. ファイルの削除
    for attachment in task.attachments:
        delete_file(attachment.file_path)
    
    # 2. 関連データの削除
    delete_related_comments(task.id)
    delete_related_notifications(task.id)
    delete_related_history(task.id)
    
    # 3. キャッシュのクリア
    clear_task_cache(task.id)
    
    return _deleted_result
```

### 4. 監査ログの記録

```python
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_with_audit(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを削除（監査ログ付き）"""
    task = _deleted_result["_model"]
    
    # 削除前の状態を保存（復元用）
    audit_log = {
        "action": "delete",
        "resource_type": "task",
        "resource_id": task.id,
        "resource_data": task.to_dict(),
        "deleted_by": get_current_user_id(),
        "deleted_at": datetime.now(),
        "ip_address": get_client_ip(),
        "user_agent": get_user_agent()
    }
    save_audit_log(audit_log)
    
    return _deleted_result
```

### 5. レスポンスモデルを必ず指定

```python
# ✅ 必須: OpenAPI仕様が正確になる
@router.delete("/tasks/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository)
def delete_task(task_id: int):
    pass
```

## 🎯 実装例

### 基本的な実装

```python
from fastapi import APIRouter
from fast_domain.endpoints import delete_endpoint
from fast_domain.schemas import GenericDeleteResponse
from src.repositories.task_repository import TaskRepository

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.delete("/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """
    タスクを削除
    
    - **task_id**: タスクID
    """
    pass
```

### 複数のルックアップ方法

```python
# IDで削除
@router.delete("/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを ID で削除"""
    pass

# キーで削除
@router.delete("/by-key/{key}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="key")
def delete_task_by_key(key: str):
    """タスクを キー で削除"""
    pass

# スラッグで削除
@router.delete("/by-slug/{slug}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="slug")
def delete_task_by_slug(slug: str):
    """タスクを スラッグ で削除"""
    pass
```

### カスタム処理付き実装

```python
from fastapi import HTTPException
from datetime import datetime

@router.delete("/{task_id}", response_model=GenericDeleteResponse[dict])
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task_complete(
    task_id: int,
    _deleted_result: dict = None,
):
    """
    タスクを削除（完全な処理付き）
    
    実行される処理:
    1. 削除前の検証
    2. 関連データのクリーンアップ
    3. 監査ログの記録
    4. 通知の送信
    """
    task = _deleted_result["_model"]
    
    # 1. 削除前の検証
    if task.status == "in_progress":
        raise HTTPException(
            status_code=400,
            detail="Cannot delete task in progress"
        )
    
    # 2. 関連データのクリーンアップ
    cleanup_task_files(task.id)
    delete_related_comments(task.id)
    delete_related_attachments(task.id)
    
    # 3. 監査ログの記録
    log_deletion(
        resource_type="task",
        resource_id=task.id,
        resource_data=task.to_dict(),
        deleted_by=get_current_user_id(),
        deleted_at=datetime.now()
    )
    
    # 4. 通知の送信
    if task.assignees:
        send_notification(
            recipients=task.assignees,
            title="Task Deleted",
            message=f"Task '{task.title}' has been deleted"
        )
    
    return _deleted_result
```

### ソフトデリート実装

```python
# Task モデルは repom の SoftDeletableMixin を持つ（delete_endpoint は使わない）
@router.delete("/{task_id}/soft", response_model=GenericDeleteResponse[dict])
def soft_delete_task(task_id: int):
    """
    タスクを論理削除
    
    レコードは削除されず、deleted_at に削除日時が入るだけです。
    """
    repo = TaskRepository()
    task = repo.get_by("id", task_id, single=True)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    # 論理削除（deleted_at を設定して commit）
    repo.soft_delete(task_id)
    
    # 監査ログ
    log_soft_deletion(
        resource_type="task",
        resource_id=task_id,
        deleted_by=get_current_user_id()
    )
    
    return {"item": task.to_dict(), "success": True, "message": "Task soft-deleted"}
```

## 🔄 復元機能の実装

論理削除したレコードを復元する機能の実装例です（`SoftDeletableMixin` を持つモデルが対象です。
`delete_endpoint` で物理削除したレコードは復元できません）：

```python
from fastapi import HTTPException

from fast_domain.schemas import GenericItemResponse

@router.post("/{task_id}/restore", response_model=GenericItemResponse[dict])
def restore_task(task_id: int):
    """
    削除されたタスクを復元
    
    ソフトデリートされたタスクのみ復元可能です。
    """
    repo = TaskRepository()
    
    # get_by() は論理削除済みレコードを除外するため、削除済みの検索には restore() を使う。
    # 削除済みのレコードがなければ False（存在しない場合も、削除されていない場合も）
    if not repo.restore(task_id):
        raise HTTPException(status_code=404, detail="Deleted task not found")
    
    task = repo.get_by("id", task_id, single=True)
    
    # 監査ログ
    log_restoration(
        resource_type="task",
        resource_id=task.id,
        restored_by=get_current_user_id()
    )
    
    return {"item": task.to_dict()}
```

削除済みレコードを含めて検索したい場合は `repo.get_by("id", task_id, single=True, include_deleted=True)`、
削除済みだけを取得したい場合は `repo.find_deleted()` を使います。

## 🔗 関連ドキュメント

- [README](./README.md) - デコレータ概要とOptional Result Pattern
- [create_endpoint](./create_endpoint.md) - 作成
- [update_endpoint](./update_endpoint.md) - 更新
