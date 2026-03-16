# fast-domain 利用側向け `order_by` 移行指示書

## 目的

`repom` と `fast-domain` の `order_by` 仕様が canonical form に統一された。

利用側パッケージでは、一覧 endpoint と Repository 定義を以下の方針で修正する必要がある。

- `order_by` は `column:asc` / `column:desc` のみ許可
- `fast_domain.dependencies.order_by_params` は使用しない
- OpenAPI 公開用の query parameter は `repom.build_order_by_query_depends()` を使う

## 必須変更

### 1. `order_by_params` の import を削除する

修正前:

```python
from fast_domain.dependencies import pagination_params, order_by_params
```

修正後:

```python
from fast_domain.dependencies import pagination_params
from repom import build_order_by_query_depends
```

### 2. endpoint の `order_params` を置き換える

修正前:

```python
order_params: dict = Depends(order_by_params)
```

修正後:

```python
order_params: dict = Depends(build_order_by_query_depends(TaskRepository))
```

`TaskRepository` の部分は、その endpoint が利用する Repository に置き換えること。

### 3. bare column の `order_by` を canonical form に変更する

修正前:

```python
repo.find(order_by="created_at")
```

修正後:

```python
repo.find(order_by="created_at:asc")
```

クライアントからの API リクエストも同様に変更すること。

修正前:

```text
GET /tasks?order_by=created_at
```

修正後:

```text
GET /tasks?order_by=created_at:asc
```

### 4. Repository の `default_order_by` を canonical form に統一する

修正前:

```python
class TaskRepository(BaseRepository[Task]):
    default_order_by = "created_at"
```

修正後:

```python
class TaskRepository(BaseRepository[Task]):
    default_order_by = "created_at:asc"
```

## 推奨変更

### 5. `list_endpoint(..., default_order_by=...)` より Repository 側の `default_order_by` を優先する

一覧の既定ソートは Repository の責務として定義することを推奨する。

推奨:

```python
class TaskRepository(BaseRepository[Task]):
    default_order_by = "created_at:desc"


@router.get("/tasks")
@list_endpoint(TaskRepository, include_count=True)
def read_tasks(...):
    pass
```

非推奨:

```python
class TaskRepository(BaseRepository[Task]):
    default_order_by = None


@router.get("/tasks")
@list_endpoint(TaskRepository, default_order_by="created_at:desc", include_count=True)
def read_tasks(...):
    pass
```

## 典型修正パターン

### 手書き endpoint

修正前:

```python
@router.get("/tasks", response_model=ListResponse)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    return find_and_serialize(
        TaskRepository,
        filter_params,
        pagination,
        order_params,
        include_count=True,
    )
```

修正後:

```python
@router.get("/tasks", response_model=ListResponse)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    return find_and_serialize(
        TaskRepository,
        filter_params,
        pagination,
        order_params,
        include_count=True,
    )
```

### `list_endpoint` 使用 endpoint

修正前:

```python
@router.get("/tasks", response_model=ListResponse)
@list_endpoint(TaskRepository, default_order_by="created_at:desc")
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

修正後:

```python
class TaskRepository(BaseRepository[Task]):
    default_order_by = "created_at:desc"


@router.get("/tasks", response_model=ListResponse)
@list_endpoint(TaskRepository)
def read_tasks(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(TaskRepository)),
    filter_params: TaskFilterParams = Depends(TaskFilterParams.as_query_depends()),
):
    pass
```

## 影響範囲の検索方法

利用側パッケージで、以下を検索して修正すること。

```text
order_by_params
default_order_by = "
order_by="
?order_by=
```

特に以下は優先確認対象。

- `Depends(order_by_params)` を使っている route
- `default_order_by = "column"` のような bare column 定義
- `repo.find(order_by="column")`
- テストで `?order_by=column` を送っている箇所

## OpenAPI での期待動作

`build_order_by_query_depends(RepositoryClass)` を使うと、OpenAPI には Repository に対応した enum 候補が出る。

例:

- `id:asc`
- `id:desc`
- `created_at:asc`
- `created_at:desc`

候補は Repository の `allowed_order_columns` とモデル実在カラムから構成される。

## 確認チェックリスト

- [ ] `order_by_params` を import していない
- [ ] `Depends(order_by_params)` を使っていない
- [ ] `order_by` の bare column を残していない
- [ ] Repository の `default_order_by` が canonical form になっている
- [ ] OpenAPI に `order_by` enum が出る
- [ ] endpoint テストが `column:asc/desc` を使っている

## 備考

旧形式の `order_by` を前提にしたコードやクライアントは、そのままでは動作しない。
