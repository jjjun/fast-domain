# タスクローダーガイド

fast-domain は basekit discovery を使って task package を読み込み、invoke task を `Collection` として組み立てます。

このガイドは、CLI 用ローダーと API 用 registry build の役割を整理したものです。

## 基本的な使い方

### 1. task package を設定する

```python
# config_hook.py
def hook_config(config):
    config.tasks.task_packages = "myapp.tasks"
    return config
```

### 2. task を定義する

```python
# src/myapp/tasks/dev.py
from fast_domain.invoke import task


@task
def test(c, verbose=False):
    """テストを実行する"""
    cmd = "uv run pytest"
    if verbose:
        cmd += " -v"
    c.run(cmd)
```

### 3. invoke から実行する

```bash
uv run invoke --list
uv run invoke dev.test --verbose
```

## task 名の決まり

Python 関数名の `snake_case` は invoke では `kebab-case` に変換されます。

```python
@task
def old_files(c):  # -> old-files
    pass


@task
def send_email(c):  # -> send-email
    pass
```

実行例:

```bash
uv run invoke cleanup.old-files
uv run invoke report.send-email
```

## ディレクトリ構成

### package ベース

```text
src/
└─ myapp/
   └─ tasks/
      ├─ __init__.py
      ├─ db.py
      ├─ dev.py
      └─ ops/
         ├─ __init__.py
         └─ deploy.py
```

この場合の task 名は:

- `db.migrate`
- `dev.test`
- `ops.deploy.staging`

設定例:

```python
config.tasks.task_packages = "myapp.tasks"
```

### project root 配下

```text
tasks/
├─ __init__.py
├─ db.py
└─ dev.py
```

設定例:

```python
config.tasks.task_packages = "tasks"
```

## ローダー API

### `load_task_collection_from_config()`

設定を元に task package を読み込み、`Collection` を構築します。CLI と API registry build の共通基盤です。

```python
from fast_domain.invoke.loader import load_task_collection_from_config

ns = load_task_collection_from_config()
```

主な処理:

1. `config.get_task_packages()` から package 一覧を解決
2. `basekit.discovery.import_from_packages()` で package を import
3. `sys.modules` から `Task` オブジェクトを収集
4. namespace ごとに `Collection` を組み立てる
5. 同一 namespace は merge する

### `load_tasks_from_config()`

CLI 用の entry point です。

```python
from fast_domain.invoke import load_tasks_from_config
from invoke import Program

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

返り値:

- `Collection`: `enable_tracking=False` の場合
- `Program`: `enable_tracking=True` の場合

## API 側の使い方

API は request ごとに `load_tasks_from_config()` を呼びません。startup 時に registry を build し、その snapshot を参照します。

流れ:

1. startup lifecycle で `refresh_task_registry()` を実行
2. `load_task_collection_from_config()` から `Collection` を構築
3. API 用 metadata と `task_name -> Task` index を snapshot 化
4. `GET /tasks` と `POST /tasks/{task_name}/run` はその snapshot を利用

### 手動 refresh

task 定義を変更した後は、次を実行して registry を更新します。

```bash
uv run invoke tasks.refresh-registry
```

## `get_task_packages()`

`FastDomainConfig` から解決済み task package 一覧を返します。

```python
from fast_domain.config import config

packages = config.get_task_packages()
```

考慮されるもの:

- 明示指定した `config.tasks.task_packages`
- feature declaration 由来の追加 package
- 重複除去後の最終 package 一覧

## よくあるトラブル

### task が見つからない

```bash
uv run invoke --list
No tasks found in collection!
```

確認点:

- `task_packages` が設定されているか
- package path が import 可能か
- task 関数に `@task` が付いているか
- package に `__init__.py` があるか

### import error

例:

```text
Failed to import task package 'myapp.tasks': ModuleNotFoundError
```

確認点:

- package がインストール対象か
- `PYTHONPATH` や package 配置が正しいか
- loader の `allowed_prefixes` に合う package か

### task 名の衝突

```python
# myapp/tasks/db.py
@task
def migrate(c):
    pass


# myapp/tasks/schema.py
@task
def migrate(c):
    pass
```

対策:

- 関数名を分ける
- namespace を分ける

## パフォーマンスと cache

- CLI は都度ローダーで task collection を組み立てる
- API は startup 時 build の registry を再利用する
- task 定義変更後は `tasks.refresh-registry` を手動実行する
- module 単位の task load ログは `DEBUG` で出力される

## 関連ガイド

- [Invoke タスク機能ガイド](./README.md)
- [Invoke API ガイド](./api.md)
- [設定ガイド](./configuration.md)
- [Issue #058: task 一覧 API の task registry 再構築を起動時キャッシュへ置き換える](../../issues/completed/058_task_api_registry_cache_for_list_endpoint.md)

## Duplicate task exports

The loader collects every public `invoke.Task` object it finds under configured
task packages. If one module imports and re-exports a `Task` object from another
module, the same object can be registered under multiple full task names.

fast-domain keeps all discovered names for backward compatibility, but the API
registry logs a warning when the same `Task` object identity appears under more
than one full task name. Treat the warning as diagnostic: no task is removed and
startup does not fail.

To avoid accidental duplicates:

- Do not re-export task objects from package `__init__.py` or convenience
  modules unless the alias is intentional.
- If a module exists only to support imports and should not be scanned for
  tasks, set `__fast_domain_skip_task_collection__ = True` in that module.
