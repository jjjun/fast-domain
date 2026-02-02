# delete_endpoint - 削除デコレータ

削除エンドポイント用デコレータ。レコード検索、削除、成功レスポンス生成を自動化します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

## 🚀 基本的な使用例

### シンプルな実装（0コード）

```python
from fastapi import APIRouter
from fast_domain.decorators import delete_endpoint
from fast_domain.dependencies import DeleteResponse

@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを削除"""
    pass
```

### カスタムルックアップフィールド

ID以外のフィールドで検索する場合：

```python
@router.delete("/tasks/by-key/{key}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="key")
def delete_task_by_key(key: str):
    """キーでタスクを削除"""
    pass
```

```python
@router.delete("/tasks/by-slug/{slug}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="slug")
def delete_task_by_slug(slug: str):
    """スラッグでタスクを削除"""
    pass
```

## ⚡ 非同期サポート

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版

```python
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")  # BaseRepository
def delete_task(task_id: int):
    """タスクを削除"""
    pass
```

### 非同期版

```python
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository)
def delete_task(task_id: int):
    pass
```

- デコレータが `_db_manager.get_sync_transaction()` / `get_async_transaction()` でセッションを自動管理
- **トランザクションは自動的に commit されます**
- セッションスコープはデコレータ内で完結
- エラー時は自動的に rollback

### 外部セッションモード（session パラメータあり）

```python
from fastapi import Depends
from fast_domain.dependencies import get_db_session

@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository)
def delete_task(
    task_id: int,
    session: Session = Depends(get_db_session),
):
    pass
```

- FastAPI の依存注入で受け取ったセッションを使用
- デコレータが明示的に `commit()` を実行
- テストの `dependency override` と完全に互換
- 複数のデータベース操作をトランザクションでまとめる場合に有用

### 推奨事項

- **通常のエンドポイント**: 内部セッションモード（シンプル）
- **複雑なトランザクション**: 外部セッションモード（柔軟）
- **テスト**: 外部セッションモードで `override_dependency`

## 🔄 カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_deleted_result` パラメータを受け取ることで、削除後の処理を追加できます：

### クリーンアップ処理

```python
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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

**注意**: `item` はリスト形式ではなく、単一オブジェクトです（DeleteResponseの仕様）。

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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository)
def delete_task(task_id: int):
    pass
# レコードが存在しない場合:
# HTTPException(status_code=404, detail="Task not found")
```

#### 400 Bad Request

ルックアップ値が提供されていない場合：

```python
# このような場合はFastAPIが自動的にバリデーションエラーを返す
DELETE /tasks/  # task_idがない
```

## 💡 ベストプラクティス

### 1. ソフトデリート vs ハードデリート

```python
# ハードデリート（デフォルト）
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを完全に削除"""
    pass

# ソフトデリート（フラグでマーク）
@router.delete("/tasks/{task_id}/soft", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def soft_delete_task(
    task_id: int,
    _deleted_result: dict = None,
):
    """タスクを論理削除"""
    task = _deleted_result["_model"]
    
    # 削除フラグを立てる（実際には削除しない）
    task.is_deleted = True
    task.deleted_at = datetime.now()
    repo = TaskRepository()
    repo.save(task)
    
    return _deleted_result
```

### 2. 削除前の検証

カスタム処理で削除前の検証を行う：

```python
from fastapi import HTTPException

@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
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
@router.delete("/tasks/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository)
def delete_task(task_id: int):
    pass
```

## 🎯 実装例

### 基本的な実装

```python
from fastapi import APIRouter
from fast_domain.decorators import delete_endpoint
from fast_domain.dependencies import DeleteResponse
from src.repositories.task_repository import TaskRepository

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.delete("/{task_id}", response_model=DeleteResponse)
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
@router.delete("/{task_id}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def delete_task(task_id: int):
    """タスクを ID で削除"""
    pass

# キーで削除
@router.delete("/by-key/{key}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="key")
def delete_task_by_key(key: str):
    """タスクを キー で削除"""
    pass

# スラッグで削除
@router.delete("/by-slug/{slug}", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="slug")
def delete_task_by_slug(slug: str):
    """タスクを スラッグ で削除"""
    pass
```

### カスタム処理付き実装

```python
from fastapi import HTTPException
from datetime import datetime

@router.delete("/{task_id}", response_model=DeleteResponse)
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
@router.delete("/{task_id}/soft", response_model=DeleteResponse)
@delete_endpoint(TaskRepository, lookup_field="id")
def soft_delete_task(
    task_id: int,
    _deleted_result: dict = None,
):
    """
    タスクを論理削除
    
    レコードは削除されず、is_deleted フラグが立つだけです。
    """
    task = _deleted_result["_model"]
    repo = TaskRepository()
    
    # 削除フラグを立てる
    task.is_deleted = True
    task.deleted_at = datetime.now()
    task.deleted_by = get_current_user_id()
    repo.save(task)
    
    # 監査ログ
    log_soft_deletion(
        resource_type="task",
        resource_id=task.id,
        deleted_by=get_current_user_id()
    )
    
    return _deleted_result
```

## 🔄 復元機能の実装

削除したレコードを復元する機能の実装例：

```python
@router.post("/{task_id}/restore", response_model=ItemResponse)
def restore_task(task_id: int):
    """
    削除されたタスクを復元
    
    ソフトデリートされたタスクのみ復元可能です。
    """
    repo = TaskRepository()
    task = repo.get_by("id", task_id, single=True)
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if not task.is_deleted:
        raise HTTPException(status_code=400, detail="Task is not deleted")
    
    # 復元
    task.is_deleted = False
    task.deleted_at = None
    task.deleted_by = None
    task.restored_at = datetime.now()
    task.restored_by = get_current_user_id()
    repo.save(task)
    
    # 監査ログ
    log_restoration(
        resource_type="task",
        resource_id=task.id,
        restored_by=get_current_user_id()
    )
    
    return {"item": task.to_dict()}
```

## 🔗 関連ドキュメント

- [README](./README.md) - デコレータ概要とOptional Result Pattern
- [create_endpoint](./create_endpoint.md) - 作成
- [update_endpoint](./update_endpoint.md) - 更新

---

**最終更新**: 2026-02-02  
**バージョン**: 1.1 (トランザクション管理改善)
