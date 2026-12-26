# update_endpoint - 更新デコレータ

更新エンドポイント用デコレータ。レコード検索、フィールド更新、配列フィールド処理、カスタムバリデーションを自動化します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |
| `array_fields` | `Iterable[str]` | `None` | 互換性のため受け付けるが、使用されず動作に影響しない |
| `exclude_fields` | `Iterable[str]` | `None` | 更新から除外するフィールド |
| `pre_save_validator` | `Callable` | `None` | 保存前カスタムバリデーション関数 |
| `unique_fields` | `list[str]` | `None` | ユニーク制約違反時のエラーメッセージに使うフィールド名 |
| `allowed_fields` | `Iterable[str] \| None` | `type(model).updatable_fields` | 更新可能フィールドの許可リスト。`None` は制限を無効にする |

## 更新可能フィールドの制限

`allowed_fields` を省略すると、更新対象モデルのクラス属性 `updatable_fields` を使います。
属性がない場合、または値が `None` の場合は許可リストによる制限を行わず、従来どおりペイロードのフィールドを更新します。
デコレータに `allowed_fields` を指定するとクラス属性の値を置き換えます。`allowed_fields=None` は許可リストの制限を明示的に無効にします。

更新エンドポイントで更新するモデルには `updatable_fields` を宣言してください。`allowed_fields` を省略し、モデルに有効な `updatable_fields` がない場合（未宣言または `None`）、初回の更新処理時にモデル名と `updatable_fields` の宣言を促す警告をモデルごとに1回記録します。`allowed_fields=None` を明示した場合は警告しません。

有効な許可リストにないフィールドがリクエストに含まれると、`422` を返し、モデルのフィールドは更新しません。
`exclude_fields` は許可リストの検査より先に適用されるため、許可リスト外でも除外対象のフィールドは無視されます。

```python
class User(BaseModel):
    updatable_fields = {"name"}


@update_endpoint(UserRepository)
def update_user(user_id: int, payload: UserUpdate):
    pass
```

`BaseModelAuto.get_update_schema()` の `info={"in_update": False}` は生成スキーマからフィールドを除外します。
`allowed_fields` は実際の更新処理で受け付けるフィールドを制限し、`exclude_fields` はデコレータ単位で更新対象をさらに狭めます。

**パラメータの宣言順序**: エンドポイント関数の **先頭のパラメータ** の値が `lookup_field` の検索値になり、
それ以降で **最初に見つかった `BaseModel` 引数** が更新ペイロードとして使われます。
ペイロードが見つからないと `400`（`Update data not provided`）です。`Depends(...)` が `BaseModel` を返す場合は、
ペイロードをそれより前に宣言してください（詳細は [README](./README.md#パラメータの宣言順序と予約名)）。

## 🚀 基本的な使用例

### シンプルな実装（0コード）

```python
from fastapi import APIRouter
from fast_domain.endpoints import update_endpoint
from fast_domain.schemas import GenericUpdateResponse

@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@router.patch("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, lookup_field="id")
def update_task(
    task_id: int,
    payload: TaskUpdate,
):
    """タスクを更新"""
    pass
```

### カスタムルックアップフィールド

```python
@router.put("/tasks/by-key/{key}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, lookup_field="key")
def update_task_by_key(
    key: str,
    payload: TaskUpdate,
):
    """キーでタスクを更新"""
    pass
```

## ⚡ 非同期サポート

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版

```python
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, lookup_field="id")  # BaseRepository
def update_task(
    task_id: int,
    payload: TaskUpdate,
):
    """タスクを更新"""
    pass
```

### 非同期版

```python
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, lookup_field="id")  # AsyncBaseRepository
async def update_task(  # async def に変更するだけ
    task_id: int,
    payload: TaskUpdate,
):
    """タスクを更新"""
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
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

- デコレータが `get_reusable_sync_transaction()` / `get_reusable_async_transaction()` でセッションを自動管理
- **トランザクションは自動的に commit されます**
- セッションスコープはデコレータ内で完結
- `_updated_result` を受け取るフックは **commit の前**（同じトランザクション内）に呼ばれるため、
  フックで例外を送出すると更新は rollback されます
- エラー時は自動的に rollback

### 外部セッションモード（session パラメータあり）

```python
from fastapi import Depends
from repom.database import get_db_session
from sqlalchemy.orm import Session

@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    session: Session = Depends(get_db_session),
):
    pass
```

- FastAPI の依存注入で受け取ったセッションを使用
- `session` という名前のパラメータでだけ外部セッションモードになります（`db` など別名だと内部セッションモードのまま）
- `get_db_session` は `repom.database` の関数です（`fast_domain.dependencies` にはありません）。
  非同期エンドポイントでは `repom.database.get_async_db_session` と `AsyncSession` を使います
- デコレータが明示的に `commit()` を実行（`update_endpoint` は `refresh()` を行いません。
  `item` は保存（flush）直後・commit 前に `to_dict()` した値です）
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

## 📦 配列フィールドの処理

`array_fields` は受け付けますが使用されません。配列フィールドはオプションの指定有無によらず、**ペイロードに含めた値でそのまま上書き**されます。

### 配列フィールドの指定

```python
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(
    TaskRepository,
    lookup_field="id",
    array_fields=["tags", "assignees", "attachments"]
)
def update_task(
    task_id: int,
    payload: TaskUpdate,
):
    """タスクを更新（配列フィールドは完全置換）"""
    pass
```

### 配列フィールドの動作

```python
# 既存データ
{
    "id": 1,
    "title": "Task 1",
    "tags": ["urgent", "backend", "api"]
}

# 更新リクエスト
PATCH /tasks/1
{
    "tags": ["urgent", "frontend"]
}

# array_fields=["tags"] の場合
# → 結果: ["urgent", "frontend"]（上書き）

# array_fields 未指定の場合も、payloadに含めた値で上書きされる
# → 結果: ["urgent", "frontend"]

# payloadに tags を含めない場合は変更されない
```

## 🔄 カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_updated_result` パラメータを受け取ることで、更新後の処理を追加できます：

### 追加情報の付与

```python
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    _updated_result: dict = None,
):
    """タスクを更新（更新者情報付き）"""
    # 更新者情報を追加
    _updated_result["item"]["updated_by"] = get_current_user_name()
    _updated_result["item"]["updated_at_display"] = format_date(
        _updated_result["item"]["updated_at"]
    )
    
    return _updated_result
```

### 変更履歴の記録

```python
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    _updated_result: dict = None,
):
    """タスクを更新（変更履歴付き）"""
    # 変更履歴を記録
    log_change_history(
        task_id=task_id,
        changes=payload.model_dump(exclude_unset=True),
        user_id=get_current_user_id()
    )
    
    return _updated_result
```

## 📤 結果の構造

### デフォルトの結果

```python
{
    "item": {
        "id": 1,
        "title": "Updated Task",
        "status": "in_progress",
        "description": "Updated description",
        "updated_at": "2025-11-17T10:30:00",
        ...
    }
}
```

### カスタム処理後の結果

```python
{
    "item": {
        "id": 1,
        "title": "Updated Task",
        "status": "in_progress",
        # カスタムフィールド
        "updated_by": "John Doe",
        "updated_at_display": "2025年11月17日 10:30",
        ...
    }
}
```

## 🛡️ バリデーション

### pre_save_validator の使用

保存前にカスタムバリデーションを実行します。

`pre_save_validator(model, model_update, repo)` は、**ペイロードを `model` に書き込んだ後**、保存の前に呼ばれます。

- `model` にはすでに **更新後の値** が入っています（ペイロードで送られたフィールドだけが上書きされ、
  送られなかったフィールドは現在値のままです）。`model_update.name != model.name` のような
  「更新前後の比較」は、`name` が送られていれば常に `False` になります
- 更新前の値が必要な場合は、SQLAlchemy の属性履歴 `sqlalchemy.inspect(model).attrs.<フィールド>.history.deleted` から
  読みます（値が実際に変わったときだけ、更新前の値が入ります）。
  `repo.get_by()` は同じセッションの同じ `model` を返すため、更新前の値は取れません
- 同期エンドポイントでは validator は同期的に呼ばれ、awaitable を返すと `TypeError` になります。非同期エンドポイントでは validator が awaitable を返した場合（`async def` validator など）は await されるため、`await repo.get_by(...)` のような非同期 repository メソッドを使用できます。通常の同期 validator は従来どおり同期的に呼ばれます
- 例外を送出すると更新は rollback されます

非同期エンドポイントでは、`async def` の validator を指定して非同期 repository lookup を実行できます。
validator は同期版と同じく、ペイロードを `model` に反映した後、保存の前に呼ばれます。

```python
async def validate_unique_name(model, model_update, repo):
    if model_update.name:
        existing = await repo.get_by("name", model_update.name, single=True)
        if existing and existing.id != model.id:
            raise HTTPException(
                status_code=400,
                detail="Task with this name already exists"
            )

@update_endpoint(TaskRepository, pre_save_validator=validate_unique_name)
async def update_task(task_id: int, payload: TaskUpdate):
    pass
```

#### 基本的な使用

```python
from fastapi import HTTPException

def validate_task_update(model, model_update, repo):
    """更新内容のバリデーション"""
    if model_update.status == "completed" and not model.description:
        raise HTTPException(
            status_code=400,
            detail="Description is required for completed tasks"
        )

@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository, pre_save_validator=validate_task_update)
def update_task(task_id: int, payload: TaskUpdate):
    """タスクを更新"""
    pass
```

#### 名前の重複チェック

```python
def validate_unique_name(model, model_update, repo):
    """名前が送信された場合のユニーク性をチェック"""
    # model.name はすでに新しい名前なので、送信値（model_update.name）で判定する。
    # 自分自身は existing.id != model.id で除外される
    if model_update.name:
        existing = repo.get_by("name", model_update.name, single=True)
        if existing and existing.id != model.id:
            raise HTTPException(
                status_code=400,
                detail="Task with this name already exists"
            )

@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(
    TaskRepository,
    pre_save_validator=validate_unique_name
)
def update_task(task_id: int, payload: TaskUpdate):
    """タスクを更新"""
    pass
```

#### 複雑なバリデーション

```python
from sqlalchemy import inspect

def validate_task_update_complex(model, model_update, repo):
    """複雑なバリデーション"""
    # 1. ステータス遷移の検証
    valid_transitions = {
        "pending": ["in_progress", "cancelled"],
        "in_progress": ["completed", "pending"],
        "completed": [],  # 完了済みは変更不可
        "cancelled": ["pending"]
    }
    
    if model_update.status:
        # model.status はすでに新しい値なので、更新前の値は属性履歴から取る
        # （値が変わっていなければ history.deleted は空）
        previous = inspect(model).attrs.status.history.deleted
        if previous:
            current_status = previous[0]
            new_status = model_update.status

            if new_status not in valid_transitions.get(current_status, []):
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot change status from {current_status} to {new_status}"
                )
    
    # 2. 親タスクの検証
    if model_update.parent_id is not None:
        if model_update.parent_id == model.id:
            raise HTTPException(
                status_code=400,
                detail="Task cannot be its own parent"
            )
        
        parent = repo.get_by("id", model_update.parent_id, single=True)
        if not parent:
            raise HTTPException(
                status_code=400,
                detail="Parent task not found"
            )

@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(
    TaskRepository,
    array_fields=["tags"],
    pre_save_validator=validate_task_update_complex
)
def update_task(task_id: int, payload: TaskUpdate):
    """タスクを更新"""
    pass
```

## 🚨 エラーハンドリング

### 自動的に処理されるエラー

#### 404 Not Found

レコードが見つからない場合：

```python
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(task_id: int, payload: TaskUpdate):
    pass

# レコードが存在しない場合:
# HTTPException(status_code=404, detail="Task not found")
```

#### 400 Bad Request

更新ペイロード（`BaseModel` の引数）が見つからない場合：

```python
# 検索値の次以降に BaseModel 引数がない
@update_endpoint(TaskRepository)
def update_task(task_id: int, note: str = None):
    pass
# PUT /tasks/1 の場合:
# HTTPException(status_code=400, detail="Update data not provided")
```

ユニーク制約に違反した場合も `400` を返します。`unique_fields` を指定すると先頭のフィールド名を使い、
指定しない場合はモデル名を含む一般的なメッセージを使います。

```python
@update_endpoint(TaskRepository, unique_fields=["name"])
def update_task(task_id: int, payload: TaskUpdate):
    pass

# HTTPException(status_code=400, detail="Task with this name already exists")
```

`unique_fields` を省略した場合の `detail` は `"Duplicate task detected"` です。ユニーク制約以外の
`IntegrityError`（外部キーや NOT NULL 制約など）は変換せず、そのまま送出します。

空の JSON `{}` は、推奨スキーマ（全フィールドが Optional）では拒否されません。何も更新せずに `200` を返します。
必須フィールドを持つスキーマの場合は FastAPI が `422` を返します。

#### 400 Bad Request - カスタムバリデーションエラー

```python
def validate_task(model, model_update, repo):
    if model_update.status == "completed" and not model.description:
        raise HTTPException(status_code=400, detail="Description required")

@update_endpoint(TaskRepository, pre_save_validator=validate_task)
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

## 🔧 技術的詳細

### Signature Modification Pattern

このデコレータは、`_updated_result` パラメータを FastAPI が解析するシグネチャから隠し、実行時に値を渡します。
隠す理由と仕組みは、README の
[内部実装ノート（FastAPI signature 書き換え）](./README.md#-内部実装ノートfastapi-signature-書き換え) を参照してください。

## 💡 ベストプラクティス

### 1. PUT vs PATCH

```python
# ✅ 両方のメソッドに対応
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@router.patch("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

### 2. 配列フィールドの扱いは明示しておく

```python
# array_fields を指定しても、指定しなくても
# payload に含めた配列フィールドはそのまま上書きされる
@update_endpoint(TaskRepository)
def update_task(task_id: int, payload: TaskUpdate):
    pass

# 読みやすさや意図の明示のために array_fields を指定してもよい
@update_endpoint(TaskRepository, array_fields=["tags", "assignees"])
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

### 3. Pydanticスキーマで部分更新を許可

```python
from pydantic import BaseModel
from typing import Optional

class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[TaskStatus] = None
    tags: Optional[List[str]] = None
    
    # 全てのフィールドをOptionalにする
```

### 4. pre_save_validatorは複雑な検証のみ

```python
# ❌ 悪い例: 単純な検証を pre_save_validator で実行
def validate_title(model, model_update, repo):
    if model_update.title and not model_update.title.strip():
        raise HTTPException(status_code=400, detail="Title cannot be empty")

# ✅ 良い例: Pydantic スキーマで検証
class TaskUpdate(BaseModel):
    title: Optional[str] = None
    
    @field_validator('title')
    def validate_title(cls, v):
        if v is not None and not v.strip():
            raise ValueError('Title cannot be empty')
        return v

# ✅ 良い例: データベース検証は pre_save_validator で実行
def validate_unique_name(model, model_update, repo):
    # model.name はすでに新しい名前。送信値で判定し、自分自身は id で除外する
    if model_update.name:
        existing = repo.get_by("name", model_update.name, single=True)
        if existing and existing.id != model.id:
            raise HTTPException(status_code=400, detail="Name already exists")
```

### 5. レスポンスモデルを必ず指定

```python
# ✅ 必須: OpenAPI仕様が正確になる
@router.put("/tasks/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(TaskRepository)
def update_task(task_id: int, payload: TaskUpdate):
    pass
```

## 🎯 実装例

### 基本的な実装

```python
from fastapi import APIRouter
from fast_domain.endpoints import update_endpoint
from fast_domain.schemas import GenericUpdateResponse
from src.repositories.task_repository import TaskRepository
from src.schemas.task import TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.put("/{task_id}", response_model=GenericUpdateResponse[dict])
@router.patch("/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(
    TaskRepository,
    lookup_field="id",
    array_fields=["tags", "assignees"]
)
def update_task(
    task_id: int,
    payload: TaskUpdate,
):
    """
    タスクを更新
    
    - **task_id**: タスクID
    - **title**: タスクのタイトル
    - **description**: タスクの説明
    - **status**: ステータス
    - **tags**: タグのリスト（完全置換）
    - **assignees**: 担当者のリスト（完全置換）
    """
    pass
```

### バリデーション付き実装

```python
def validate_task_update(model, model_update, repo):
    """更新内容のバリデーション"""
    # 完了にするには、更新後の model（ペイロード適用済み）が条件を満たす必要がある
    if model_update.status == "completed":
        if not model.description or not model.description.strip():
            raise HTTPException(
                status_code=400,
                detail="Description is required for completed tasks"
            )
        if not model.assignees:
            raise HTTPException(
                status_code=400,
                detail="At least one assignee is required for completed tasks"
            )

@router.put("/{task_id}", response_model=GenericUpdateResponse[dict])
@router.patch("/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(
    TaskRepository,
    lookup_field="id",
    array_fields=["tags", "assignees"],
    pre_save_validator=validate_task_update
)
def update_task(task_id: int, payload: TaskUpdate):
    """タスクを更新（バリデーション付き）"""
    pass
```

### カスタム処理付き実装

```python
@router.put("/{task_id}", response_model=GenericUpdateResponse[dict])
@router.patch("/{task_id}", response_model=GenericUpdateResponse[dict])
@update_endpoint(
    TaskRepository,
    array_fields=["tags"]
)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    _updated_result: dict = None,
):
    """タスクを更新（履歴とログ付き）"""
    # 1. 変更履歴を記録
    changes = payload.model_dump(exclude_unset=True)
    log_change_history(
        task_id=task_id,
        changes=changes,
        user_id=get_current_user_id()
    )
    
    # 2. 通知を送信（ステータス変更時のみ）
    #    _updated_result["item"] は更新後の値（更新前の値は pre_save_validator で取得する）
    if "status" in changes:
        send_status_change_notification(
            task_id=task_id,
            new_status=_updated_result["item"]["status"]
        )
    
    # 3. 追加情報を付与
    _updated_result["item"]["updated_by"] = get_current_user_name()
    
    return _updated_result
```

## 🔗 関連ドキュメント

- [README](./README.md) - デコレータ概要とOptional Result Pattern
- [create_endpoint](./create_endpoint.md) - 作成
- [delete_endpoint](./delete_endpoint.md) - 削除
