# create_endpoint - 作成デコレータ

作成エンドポイント用デコレータ。データ保存、ユニーク制約違反の処理、カスタムバリデーションを自動化します。

## 📋 パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `unique_fields` | `List[str]` | `None` | ユニーク制約フィールド（エラーメッセージ改善用） |
| `pre_save_validator` | `Callable` | `None` | 保存前カスタムバリデーション関数 |

**パラメータの宣言順序**: エンドポイント関数の **先頭のパラメータ** がペイロード（Pydantic モデル）として使われます。
先頭のパラメータが Optional で、その値が `None` だと `400`（`Payload is required`）になります。`session` などは payload より後ろに宣言してください
（詳細は [README](./README.md#パラメータの宣言順序と予約名)）。

## 🚀 基本的な使用例

### シンプルな実装（0コード）

```python
from fastapi import APIRouter
from fast_domain.endpoints import create_endpoint
from fast_domain.schemas import GenericCreateResponse

@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass
```

### 成功時のステータスコード

`create_endpoint` は成功時のステータスコードを設定しません。`@router.post` に `status_code` を指定しなければ、
作成に成功したレスポンスのステータスコードは FastAPI の既定値の `200` になります。`201` を返す場合は、
route 側で `status_code=201` を指定します。

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict], status_code=201)
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass
```

### ユニークフィールド指定

IntegrityErrorが発生した際、より明確なエラーメッセージを返します（現在は先頭のフィールドのみ使用）：

`unique_fields` オプションはユニーク制約違反にのみ適用され、それ以外の `IntegrityError` は変換せずそのまま送出します。

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass
```

**エラーメッセージの比較:**

| 設定 | エラーメッセージ |
|-----|----------------|
| `unique_fields=["title", "key"]` | `"Task with this title already exists"`（先頭フィールドのみ） |
| `unique_fields` なし | `"Duplicate task detected"` |

## ⚡ 非同期サポート

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)  # BaseRepository
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass
```

### 非同期版

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)  # AsyncBaseRepository
async def create_task(payload: TaskCreate):  # async def に変更するだけ
    """タスクを作成"""
    pass
```

**変更点:**
- `def` → `async def`
- `BaseRepository` → `AsyncBaseRepository`
- デコレータは同じまま

詳細は [Async Support Guide](../async_support_guide.md) を参照してください。

## 🔄 カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_created_result` パラメータを受け取ることで、作成後の処理を追加できます：

- フックは **commit の後** に呼ばれます。フックで例外を送出しても、作成済みのレコードは取り消されません
- 同期の内部セッションモードでは、フックが呼ばれる時点でセッションは閉じています。
  `_created_result["_model"]` は commit で expire された detached インスタンスなので、
  属性を読むと `DetachedInstanceError` になります。作成結果は **`_created_result["item"]`（dict）から読んでください**。
- 非同期の内部セッションモードでは `expire_on_commit=False` のため、セッション終了後も読み込み済みのカラム属性を読めます。未ロードの relationship は遅延読み込みできません。
- 外部セッションモードではデコレータが `refresh()` するため、フックから `_model` を使用できます。

### 通知の送信

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(
    payload: TaskCreate,
    _created_result: dict = None,
):
    """タスクを作成して通知を送信"""
    task = _created_result["item"]
    
    # 通知を送信
    send_notification(
        title="New Task Created",
        message=f"Task '{task['title']}' has been created"
    )
    
    return _created_result
```

### 追加情報の付与

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(
    payload: TaskCreate,
    _created_result: dict = None,
):
    """タスクを作成（追加情報付き）"""
    task = _created_result["item"]
    
    # 追加情報を付与
    _created_result["item"]["created_by_name"] = get_current_user_name()
    _created_result["item"]["initial_status"] = "pending"
    
    return _created_result
```

## 🧩 セッション管理

デコレータは2つのセッションモードをサポートします：

### 内部セッションモード（session パラメータなし）

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    pass
```

- デコレータが `get_reusable_sync_transaction()` / `get_reusable_async_transaction()` でセッションを自動管理
- **トランザクションは自動的に commit されます**
- セッションスコープはデコレータ内で完結（`_created_result` を受け取るフックが呼ばれるのは commit・セッション終了の後。
  そのため `_created_result["_model"]` ではなく `_created_result["item"]` を使う）
- エラー時は自動的に rollback

### 外部セッションモード（session パラメータあり）

```python
from fastapi import Depends
from repom.database import get_db_session
from sqlalchemy.orm import Session

@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(
    payload: TaskCreate,
    session: Session = Depends(get_db_session),
):
    pass
```

- FastAPI の依存注入で受け取ったセッションを使用
- `session` という名前のパラメータでだけ外部セッションモードになります（`db` など別名だと内部セッションモードのまま）
- `get_db_session` は `repom.database` の関数です（`fast_domain.dependencies` にはありません）。
  非同期エンドポイントでは `repom.database.get_async_db_session` と `AsyncSession` を使います
- デコレータが明示的に `commit()` と `refresh()` を実行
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

## 📤 結果の構造

### デフォルトの結果

```python
{
    "item": {
        "id": 1,
        "title": "New Task",
        "status": "pending",
        "description": "Task description",
        "created_at": "2025-11-17T10:00:00",
        ...
    }
}
```

### カスタム処理後の結果

```python
{
    "item": {
        "id": 1,
        "title": "New Task",
        "status": "pending",
        # カスタムフィールド
        "created_by_name": "John Doe",
        "initial_status": "pending",
        ...
    }
}
```

## サーバー管理フィールド

`create_endpoint` は payload を保存する前にモデルの主キーと `deleted_at` を確認します。
payload schema がこれらのフィールドを宣言していない場合、追加フィールドとして渡された値を
保存データから除外します。`extra="allow"` の手書き schema でも、未宣言の主キーや
`deleted_at` は保存されません。

自動生成 schema では、未知のリクエストフィールドは Pydantic の既定動作に従って無視されます。

意図して値を受け取る場合は schema にフィールドを明示してください。`BaseModelAuto` の自然キーを
Create schema に含める場合は、カラムに `info={'in_create': True}` を指定します。自動生成された
Create/Update schema では、主キー、`created_at`、`updated_at`、`deleted_at`、および
`info={'server_managed': True}` のカラムはデフォルトで除外されます。

```python
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

natural_key: Mapped[str] = mapped_column(
    String(100), primary_key=True, info={"in_create": True}
)
```

## 🛡️ バリデーション

### pre_save_validator の使用

保存前にカスタムバリデーションを実行します。

同期エンドポイントでは validator は同期的に呼ばれ、awaitable を返すと `TypeError` になります。非同期エンドポイントでは validator が awaitable を返した場合（`async def` validator など）は await されるため、`await repo.get_by(...)` のような非同期 repository メソッドを使用できます。検証で例外が発生した場合、payload は保存されません。

#### 基本的な使用

```python
from fastapi import HTTPException

def validate_task_name(payload: TaskCreate, repo: TaskRepository):
    """名前の重複をチェック"""
    existing = repo.get_by("name", payload.name, single=True)
    if existing:
        raise HTTPException(
            status_code=400,
            detail="Task with this name already exists"
        )

@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, pre_save_validator=validate_task_name)
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass
```

#### 複雑なバリデーション

```python
def validate_task_creation(payload: TaskCreate, repo: TaskRepository):
    """複雑なバリデーション"""
    # 1. タイトルの重複チェック
    if repo.get_by("title", payload.title, single=True):
        raise HTTPException(status_code=400, detail="Title already exists")
    
    # 2. 親タスクの存在チェック
    if payload.parent_id:
        parent = repo.get_by("id", payload.parent_id, single=True)
        if not parent:
            raise HTTPException(status_code=400, detail="Parent task not found")
        if parent.status == "completed":
            raise HTTPException(status_code=400, detail="Cannot add subtask to completed task")
    
    # 3. タグの検証
    if payload.tags:
        valid_tags = get_valid_tags()
        invalid_tags = [tag for tag in payload.tags if tag not in valid_tags]
        if invalid_tags:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid tags: {', '.join(invalid_tags)}"
            )

@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, pre_save_validator=validate_task_creation)
def create_task(payload: TaskCreate):
    """タスクを作成"""
    pass
```

## 🚨 エラーハンドリング

### 自動的に処理されるエラー

#### 400 Bad Request - IntegrityError

ユニーク制約違反が発生した場合：

ユニーク制約違反のみを `400` に変換します。NOT NULL、外部キー、CHECK 制約違反は変換せず、そのまま送出します。

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(payload: TaskCreate):
    pass

# 重複が発生した場合:
# HTTPException(status_code=400, detail="Task with this title already exists")
```

#### 422 Unprocessable Entity - ペイロードの欠落または不正

必須の `payload: TaskCreate` がないリクエストや、必須フィールドを含まない `{}` は、デコレータの前に FastAPI のバリデーションで `422` になります。

#### 400 Bad Request - ペイロードなし

デコレータの `Payload is required` は、先頭の引数が Optional で、その値が `None` の場合に発生します。

```python
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate | None = None):
    pass
# POST /tasks で body を省略すると、HTTPException(status_code=400, detail="Payload is required")
```

#### 400 Bad Request - カスタムバリデーションエラー

`pre_save_validator` で発生したエラー：

```python
def validate_task(payload, repo):
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title cannot be empty")

@create_endpoint(TaskRepository, pre_save_validator=validate_task)
def create_task(payload: TaskCreate):
    pass
```

## 💡 ベストプラクティス

### 1. Pydanticスキーマで基本バリデーション

```python
from pydantic import BaseModel, field_validator

class TaskCreate(BaseModel):
    title: str
    description: str
    status: TaskStatus = TaskStatus.PENDING
    
    # ✅ 基本的なバリデーションはここで
    @field_validator('title')
    def validate_title(cls, v):
        if not v or not v.strip():
            raise ValueError('Title cannot be empty')
        if len(v) > 200:
            raise ValueError('Title too long')
        return v.strip()
    
    @field_validator('description')
    def validate_description(cls, v):
        if v and len(v) > 1000:
            raise ValueError('Description too long')
        return v
```

### 2. pre_save_validatorは複雑な検証のみ

```python
# ❌ 悪い例: 単純な検証を pre_save_validator で実行
def validate_title(payload, repo):
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title cannot be empty")

# ✅ 良い例: データベースクエリが必要な検証のみ
def validate_unique_title(payload, repo):
    existing = repo.get_by("title", payload.title, single=True)
    if existing:
        raise HTTPException(status_code=400, detail="Title already exists")
```

### 3. unique_fieldsを明示的に指定

```python
# ✅ 良い例: ユニークフィールドを明示
@create_endpoint(TaskRepository, unique_fields=["title"])

# ❌ 悪い例: 指定なし（エラーメッセージが不明確）
@create_endpoint(TaskRepository)
```

### 4. レスポンスモデルを必ず指定

```python
# ✅ 必須: OpenAPI仕様が正確になる
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    pass
```

### 5. 適切なHTTPステータスコード

```python
def validate_task(payload, repo):
    # ✅ 400: クライアントエラー（バリデーションエラー）
    if not is_valid(payload):
        raise HTTPException(status_code=400, detail="Invalid data")
    
    # ✅ 409: リソース競合（重複など）
    if exists(payload):
        raise HTTPException(status_code=409, detail="Resource already exists")
    
    # ✅ 403: 権限エラー
    if not has_permission():
        raise HTTPException(status_code=403, detail="Permission denied")
```

## 🎯 実装例

### 基本的な実装

```python
from fastapi import APIRouter
from fast_domain.endpoints import create_endpoint
from fast_domain.schemas import GenericCreateResponse
from src.repositories.task_repository import TaskRepository
from src.schemas.task import TaskCreate

router = APIRouter(prefix="/tasks", tags=["tasks"])

@router.post("", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(payload: TaskCreate):
    """
    タスクを作成
    
    - **title**: タスクのタイトル（必須、ユニーク）
    - **description**: タスクの説明
    - **status**: ステータス（デフォルト: pending）
    - **tags**: タグのリスト
    """
    pass
```

### バリデーション付き実装

```python
from fastapi import HTTPException

def validate_task_creation(payload: TaskCreate, repo: TaskRepository):
    """作成前のバリデーション"""
    # タイトルの重複チェック
    if repo.get_by("title", payload.title, single=True):
        raise HTTPException(
            status_code=400,
            detail="Task with this title already exists"
        )
    
    # 親タスクの検証
    if payload.parent_id:
        parent = repo.get_by("id", payload.parent_id, single=True)
        if not parent:
            raise HTTPException(
                status_code=400,
                detail="Parent task not found"
            )

@router.post("", response_model=GenericCreateResponse[dict])
@create_endpoint(
    TaskRepository,
    unique_fields=["title"],
    pre_save_validator=validate_task_creation
)
def create_task(payload: TaskCreate):
    """タスクを作成（バリデーション付き）"""
    pass
```

### カスタム処理付き実装

```python
@router.post("", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository, unique_fields=["title"])
def create_task(
    payload: TaskCreate,
    _created_result: dict = None,
):
    """タスクを作成（通知とログ付き）"""
    task = _created_result["item"]
    
    # 1. 通知を送信
    send_notification(
        title="New Task",
        message=f"Task '{task['title']}' has been created",
        recipients=get_team_members()
    )
    
    # 2. アクティビティログを記録
    log_activity(
        action="task_created",
        task_id=task["id"],
        user_id=get_current_user_id()
    )
    
    # 3. 追加情報を付与
    _created_result["item"]["created_by_name"] = get_current_user_name()
    
    return _created_result
```

## 🔗 関連ドキュメント

- [README](./README.md) - デコレータ概要とOptional Result Pattern
- [update_endpoint](./update_endpoint.md) - 更新
- [delete_endpoint](./delete_endpoint.md) - 削除
