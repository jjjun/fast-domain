# CRUD Endpoint Decorators

FastAPI の CRUD エンドポイントを **0コード（または最小限のコード）** で実装できるデコレータ群です。

## 🎯 概要

これらのデコレータは、データ取得、バリデーション、レスポンス整形などの定型処理を自動化し、開発効率を大幅に向上させます。

### 主な特徴

- ✅ **ボイラープレートコードの削減**: 従来の1/5以下のコード量
- ✅ **一貫性のある実装**: 全エンドポイントで統一されたパターン
- ✅ **柔軟性**: Optional Result Pattern で必要な時だけカスタマイズ可能
- ✅ **エラーハンドリング**: 404, 400 などの HTTP エラーを自動処理
- ✅ **repom 統合**: BaseRepository と完全統合
- ✅ **Repository Pattern A/B サポート**: Pattern A（推奨）と Pattern B
  （カスタム初期化が必要な場合）の両方を自動検出
- ✅ **自動トランザクション管理**: 内部セッションモードで自動commit/rollback
- ✅ **柔軟なセッション管理**: 内部セッションと外部セッション（`Depends(get_db_session)`）の両方をサポート

### セッション管理

デコレータは2つのセッションモードをサポートします：

#### 内部セッションモード（推奨）

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    pass  # デコレータがトランザクションを自動管理
```

- `session` パラメータなし
- 作成/更新/削除系は `get_reusable_sync_transaction()` / `get_reusable_async_transaction()` でトランザクションを自動管理
- **自動commit/rollback** でシンプルに実装可能
- 参照系（list/read）は `get_reusable_sync_session()` / `get_reusable_async_session()` を使用

#### 外部セッションモード（複雑な処理向け）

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
    pass  # 外部セッションを使用
```

- `session` パラメータあり
- 外部セッションモードに切り替わるのは、パラメータ名が **`session` と完全に一致する場合だけ**
  （`db` など別名で `Depends(get_db_session)` を受けても、そのセッションは使われず内部セッションモードのまま）
- FastAPI の依存注入で渡されたセッションを使用
- `get_db_session` は `repom.database` の関数です（`fast_domain.dependencies` にはありません）。
  非同期エンドポイントでは `repom.database.get_async_db_session` と `AsyncSession` を使います
- テストの `dependency override` と完全に互換
- 複数のデータベース操作を1つのトランザクションにまとめる場合に有用

### Repository Pattern について

fast-domain は repom の BaseRepository Pattern A/B の両方をサポートします：

- **Pattern A（推奨）**: `__init__` を定義せず、Generic[Model] から model を自動推論
- **Pattern B（条件付き推奨）**: カスタム初期化が必要な場合に、明示的な
  `__init__` で model を指定

デコレータは自動的に Pattern を検出し、適切にインスタンス化します。  
詳細は [Repository Pattern Guide](../repository_pattern_guide.md) を参照してください。

## 📚 デコレータ一覧

| デコレータ | 用途 | ドキュメント |
|-----------|------|-------------|
| `list_endpoint` | リスト取得（ページネーション、フィルタ、ソート） | [詳細](./list_endpoint.md) |
| `read_endpoint` | 単一アイテム取得 | [詳細](./read_endpoint.md) |
| `create_endpoint` | 新規作成 | [詳細](./create_endpoint.md) |
| `update_endpoint` | 更新 | [詳細](./update_endpoint.md) |
| `delete_endpoint` | 削除 | [詳細](./delete_endpoint.md) |

## 🚀 クイックスタート

### 最小限の実装例

```python
from fastapi import APIRouter, Depends
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import list_endpoint, read_endpoint, create_endpoint
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericCreateResponse, GenericItemResponse, GenericListResponse

router = APIRouter()

# リスト取得（0コード）
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
):
    pass

# 単一アイテム取得（0コード）
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int):
    pass

# 作成（0コード）
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)
def create_task(payload: TaskCreate):
    pass
```

**各エンドポイント約5行のみ！**

## 🔄 非同期サポート（Async Support）

**全てのデコレータは同期・非同期を自動判定します。**

関数を `async def` にするだけで、自動的に非同期版が使われます。

### 同期版（既存コード）

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)  # BaseRepository
def create_task(payload: TaskCreate):
    pass
```

### 非同期版（async def にするだけ）

```python
@router.post("/tasks", response_model=GenericCreateResponse[dict])
@create_endpoint(TaskRepository)  # AsyncBaseRepository
async def create_task(payload: TaskCreate):  # ← async def
    pass
```

### 判定の仕組み

デコレータは `inspect.iscoroutinefunction()` で関数の型を判定し、適切なラッパーを返します：

- `async def` → 非同期版（`await repo.dict_save(...)`）
- 普通の `def` → 同期版（`repo.dict_save(...)`）

### 使い分けガイド

| 項目 | 同期版 | 非同期版 |
|------|--------|---------|
| 関数定義 | `def` | `async def` |
| Repository | `BaseRepository` | `AsyncBaseRepository` |
| Session | `Session` | `AsyncSession` |
| 用途 | 既存コード、シンプルなAPI | 高並行性、I/Oバウンド |

詳細は [Async Support Guide](../async_support_guide.md) を参照してください。

### 非同期関数での注意点

Optional Result Pattern を非同期関数で使用する場合、結果パラメータは **通常の dict** として渡されます：

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
async def read_task(task_id: int, _item_result: dict = None):
    # _item_result は dict として渡される（coroutine ではない）
    _item_result["item"]["extra_field"] = "custom_value"
    return _item_result
```

デコレータが内部で `await _call_with_optional_result_async()` を使用するため、ユーザー関数には通常の dict が渡されます。

## 🔄 Optional Result Pattern

全てのデコレータは「Optional Result Pattern」をサポートしています。

### パターン 1: パラメータなし（80%のケース）

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int):
    pass  # デコレータが全ての処理を実行
```

### パターン 2: パラメータあり（20%のケース）

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int, _item_result: dict = None):
    # カスタム処理
    _item_result["item"]["extra_field"] = "custom_value"
    return _item_result
```

### 結果パラメータ名

| デコレータ | パラメータ名 | 型 |
|-----------|-------------|-----|
| `list_endpoint` | `_list_result` | `dict` |
| `read_endpoint` | `_item_result` | `dict` |
| `create_endpoint` | `_created_result` | `dict` |
| `update_endpoint` | `_updated_result` | `dict` |
| `delete_endpoint` | `_deleted_result` | `dict` |

### 重要な注意事項

これらのパラメータは **FastAPIのシグネチャから隠されています**：
- ✅ Pydanticバリデーションエラー（先頭アンダースコア）を回避
- ✅ デコレータが実行時に注入
- ✅ IDEの警告は無視しても安全

### パラメータの宣言順序と予約名

デコレータはエンドポイント関数の引数を **宣言順** または **名前** で解決します。

| デコレータ | 解決方法 | 満たさない場合 |
|-----------|---------|---------------|
| `read_endpoint` / `delete_endpoint` | **先頭のパラメータ**の値を `lookup_field` の検索値にする | 値が `None` なら `400` `Lookup value not provided`。先頭が検索値以外（依存注入の値など）だと、その値で検索してしまう |
| `update_endpoint` | 先頭のパラメータが検索値。それ以降で **最初の `BaseModel` 引数**が更新ペイロード | ペイロードがなければ `400` `Update data not provided` |
| `create_endpoint` | **先頭のパラメータ**がペイロード（`model_dump()` を呼ぶ Pydantic モデル） | `None` なら `400` `Payload is required` |
| `list_endpoint` | 名前で解決: `pagination`（必須）、`order_params`（必須）、`filter_params`（任意）、`include_count`（任意） | 必須の引数がなければ装飾時に `TypeError`（不足している引数名を表示） |

- 検索値・ペイロードは、`Depends(...)` や `session` より **前** に宣言します
- 該当レコードがなければ `404`（`detail` は `"<モデル名> not found"`）
- 外部セッションモードは `session` という名前のパラメータでだけ有効になります（前述）

## 🛠️ 技術的背景

### Signature Modification Pattern

デコレータは `wrapper.__signature__` を変更して、結果パラメータをFastAPIのパラメータ検査から隠します。

#### 問題

FastAPI で PUT/PATCH エンドポイントを実装する際：

1. FastAPI は `inspect.signature()` でパラメータを解析
2. PUT/PATCH では、デフォルト値を持つパラメータをボディフィールドと解釈
3. Pydantic は先頭アンダースコアのフィールド名を拒否

```python
# これはエラーになる
@router.put("/tasks/{task_id}")
def update_task(task_id: int, payload: TaskUpdate, _result: dict = None):
    pass
# NameError: Fields must not use names with leading underscores
```

#### 解決策

```python
def _hide_parameter_from_signature(func, param_name, wrapper=None):
    sig = inspect.signature(func)
    new_params = [p for n, p in sig.parameters.items() if n != param_name]
    if wrapper:
        wrapper.__signature__ = sig.replace(parameters=new_params)
    return sig
```

**仕組み:**
1. オリジナルのシグネチャを保存
2. 結果パラメータを除外した新しいシグネチャを作成
3. ラッパー関数のシグネチャを上書き
4. デコレータが実行時に結果パラメータを kwargs 経由で注入

詳細: [内部実装ノート（FastAPI signature 書き換え）](#-内部実装ノートfastapi-signature-書き換え)

## 📖 詳細ドキュメント

各デコレータの詳細な使用方法については、個別のドキュメントを参照してください：

- **[list_endpoint](./list_endpoint.md)** - リスト取得の詳細（ページネーション、フィルタ、ソート）
- **[read_endpoint](./read_endpoint.md)** - 単一アイテム取得の詳細（カスタムルックアップフィールド）
- **[create_endpoint](./create_endpoint.md)** - 作成の詳細（ユニーク制約、バリデーション）
- **[update_endpoint](./update_endpoint.md)** - 更新の詳細（配列フィールド、部分更新）
- **[delete_endpoint](./delete_endpoint.md)** - 削除の詳細（カスタムクリーンアップ）

## 🎓 ベストプラクティス

### 1. 単純なケースは `pass` を使う

```python
@router.get("/tasks", response_model=GenericListResponse[dict])
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
):
    pass  # デコレータが全て処理
```

`list_endpoint` は `pagination` と `order_params` を必須とします。どちらかを省略すると装飾時に
`TypeError` になり、エラーメッセージに不足している引数名が表示されます。

### 2. カスタム処理が必要な場合のみ結果パラメータを使う

```python
@router.get("/tasks/{task_id}", response_model=GenericItemResponse[dict])
@read_endpoint(TaskRepository)
def read_task(task_id: int, _item_result: dict = None):
    # 特殊な処理のみ記述
    _item_result["item"]["computed"] = calculate(...)
    return _item_result
```

### 3. pre_save_validatorは複雑な検証のみに使用

単純な検証はPydanticスキーマで行い、複雑な検証（データベースクエリが必要など）のみ `pre_save_validator` を使用します。

### 4. Response Modelを常に指定

```python
@router.get("/tasks", response_model=GenericListResponse[dict])  # 必須
@list_endpoint(TaskRepository)
def read_tasks(...):
    pass
```

これにより、OpenAPI仕様が正確になり、クライアントコード生成が適切に行われます。

## 🔗 関連ドキュメント

- **[Async Support Guide](../async_support_guide.md)**: 非同期サポートの詳細
- **[Repository Pattern Guide](../repository_pattern_guide.md)**: Pattern A/B の補足
- **repom README: `submod/repom/README.md`（`submod/repom` が存在する場合）**: BaseRepository と BaseModel の詳細

---

**最終更新**: 2026-02-02  
**バージョン**: 2.1 (トランザクション管理改善)


## 🧠 内部実装ノート（FastAPI signature 書き換え）

`update_endpoint` などで Optional Result Pattern を使う際、`_updated_result` のような隠しパラメータをデコレータが実行時注入します。

### 背景

FastAPI は `inspect.signature()` で関数パラメータを解析します。PUT/PATCH ではデフォルト値付きパラメータがボディ候補として解釈され、
Pydantic は先頭アンダースコアのフィールド名を拒否するため、そのままだと `NameError` になります。

### 対応パターン

デコレータ側で `wrapper.__signature__` を上書きし、隠しパラメータを FastAPI から見えないようにします。

1. 元シグネチャを取得
2. 隠しパラメータ（例: `_updated_result`）を除外した新シグネチャを作成
3. `wrapper.__signature__` に設定
4. 実行時に `kwargs` 経由で値を注入

この方式により、利用者はシンプルな関数定義を保ちつつ、後処理カスタマイズだけを安全に追加できます。

### なぜこの方式か

- FastAPI のシグネチャ解析と整合する
- ボイラープレートを最小化できる
- 既存デコレータ API を維持したまま拡張できる

### 注意

- `__signature__` 操作は Python 標準 `inspect` API の範囲で行う
- 隠しパラメータの命名や注入条件はデコレータ間で一貫させる
- 詳細な利用例は `update_endpoint` ガイドを参照

## Bulk operations

`fast_domain.bulk` の `run_bulk()` と `run_bulk_async()` は、キーを最初に現れた順で
重複排除し、キーごとに SAVEPOINT を作成して処理します。`UNCHANGED` を返しても
SAVEPOINT は維持され、処理中の書き込みは呼び出し元のトランザクションに残ります。
既定の上限は `DEFAULT_MAX_KEYS` (1000) です。上限を超える入力は処理開始前に
`ValidationError` になります。

`run_bulk_async()` は `AsyncSession` に加えて同期 `Session` も受け取れます。同期
request transaction の中でネットワーク呼び出しなどの非同期処理を行う場合、各キーの
SAVEPOINT は同期コンテキストで開かれ、処理関数は `await` されます。

```python
from fast_domain.bulk import BulkKeyError, run_bulk
from fast_domain.schemas import BulkResponse

results = run_bulk(session, keys, update_one, build_rows=load_rows)
response = BulkResponse.from_outcomes(results)
```

`ResourceNotFoundError`、`ValidationError`、`ConflictError`、
`DuplicateResourceError`、一意制約違反は、それぞれ `not_found`,
`validation_error`, `conflict` のエラーコードになります。レスポンスのメッセージは
固定文で、例外の詳細は含みません。サービス固有の公開エラーには
`BulkKeyError(code, message)` を使うと、指定したコードとメッセージがそのまま返ります。
これら以外の例外は呼び出し元へ送出されます。`build_rows` はエラー以外のキーを
処理順に一度だけ受け取り、その戻り値の対応行を各結果の `row` に設定します。
見つからないキーやエラー結果の `row` は `None` です。レスポンス配列のフィールド名は
`results` です。

FastAPI の route で `response_model=BulkResponse[int, RowModel]` を指定すると、OpenAPI に
`row` のモデル schema が含まれます。`BulkResponse[K]` の 1 引数形式も引き続き使え、
その場合の `row` は `Any` です。`code` の選択肢を OpenAPI に含める場合は、利用側が
response model を再定義し、`Literal` で値を絞ってください。

## Public imports

Use `fast_domain.endpoints` for public decorator imports only:

```python
from fast_domain.endpoints import (
    list_endpoint,
    read_endpoint,
    create_endpoint,
    update_endpoint,
    delete_endpoint,
)
```

Internal helper functions live in `fast_domain.endpoints.base` and are not
exported from the package root.
