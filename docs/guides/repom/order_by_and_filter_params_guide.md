# order_by / FilterParams の FastAPI 統合ガイド

**このドキュメントについて**: `fast_domain.repom` が提供する `build_order_by_query_depends()`
と `FilterParams.as_query_depends()` の使い方をまとめたガイドです。どちらも repom の
FastAPI-agnostic な introspection API（`get_order_by_columns` などの order_by ヘルパー、
`FilterParams` 本体）の上に、FastAPI の `Depends()` 連携を追加する薄いレイヤーです。

repom 側の一次資料:
- `submod/repom/docs/guides/repository/order_by_guide.md`（order_by の introspection API）
- `submod/repom/docs/guides/repository/repository_filter_params_guide.md`（`FilterParams` 本体、`find_by_params()`）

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

---

## FilterParams.as_query_depends()

`fast_domain.repom.FilterParams` は repom の `FilterParams` を継承し、
`as_query_depends()` を使って FastAPI の `Depends()` と組み合わせられるようにします。

```python
from fastapi import APIRouter, Depends
from fast_domain.repom import FilterParams

class TaskFilterParams(FilterParams):
    status: Optional[str] = None
    priority: Optional[str] = None

router = APIRouter()

@router.get("/tasks")
def list_tasks(
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends())
):
    repo = TaskRepository()
    tasks = repo.find_by_params(filter_params)
    return tasks
```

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
from repom import BaseRepository
from fast_domain.repom import FilterParams
from typing import Optional, List

# FilterParams 定義
class UserFilterParams(FilterParams):
    name: Optional[str] = None
    email: Optional[str] = None
    is_active: Optional[bool] = None

# リポジトリ定義
class UserRepository(BaseRepository[User]):
    def _build_filters(self, params: Optional[UserFilterParams]) -> list:
        if not params:
            return []

        filters = []
        if params.name:
            filters.append(User.name.like(f"%{params.name}%"))
        if params.email:
            filters.append(User.email == params.email)
        if params.is_active is not None:
            filters.append(User.is_active == params.is_active)

        return filters

    def find_by_params(self, params: Optional[UserFilterParams] = None, **kwargs):
        filters = self._build_filters(params)
        return self.find(filters=filters, **kwargs)

    def count_by_params(self, params: Optional[UserFilterParams] = None) -> int:
        filters = self._build_filters(params)
        return self.count(filters=filters)

# FastAPI エンドポイント
router = APIRouter()

@router.get("/users")
def list_users(
    filter_params: UserFilterParams = Depends(UserFilterParams.as_query_depends()),
    offset: int = 0,
    limit: int = 10
):
    repo = UserRepository()
    users = repo.find_by_params(filter_params, offset=offset, limit=limit)
    total = repo.count_by_params(filter_params)

    return {
        "items": [user.to_dict() for user in users],
        "total": total,
        "offset": offset,
        "limit": limit
    }
```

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

## 関連ドキュメント

- **repom bridge layer 概要**: [README.md](README.md)
- **BaseModelAuto ガイド**: [base_model_auto_guide.md](base_model_auto_guide.md)
- **FilterParams 本体・find_by_params()**: `submod/repom/docs/guides/repository/repository_filter_params_guide.md`
- **order_by introspection API**: `submod/repom/docs/guides/repository/order_by_guide.md`

---

**最終更新**: 2026-09-01
