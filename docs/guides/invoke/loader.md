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
from fast_domain.invoke.loader import load_tasks_from_config
from invoke import Program

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

`fast_domain.invoke` package は `load_tasks_from_config` を re-export しないため、
`fast_domain.invoke.loader` から import します。

返り値:

- `Collection`: `enable_tracking=False` の場合
- `Program`: `enable_tracking=True` の場合

`tasks.py` は `Program` から `namespace` だけを取り出し、invoke CLI は自前の `Program` を作ります。
返された `Program` の `TrackedExecutor` は CLI では使われないため、`TaskLog` を記録するには
`invoke.yaml` の `tasks.executor_class` に `fast_domain.invoke.executor.TrackedExecutor` を
指定します ([TaskLog / Tracking ガイド](./tracked_task.md#cli-での-tracking-の有効化) 参照)。
`async def` で宣言した task 本体を CLI で実行する場合も、同じ指定が必要です。指定しないと、
task 本体は実行されないまま、`invoke` コマンドが終了コード 0 で終了します
([Invoke タスク機能ガイド](./README.md#cli-実行の-tasklog-記録) 参照)。

## API 側の使い方

API は request ごとに `load_tasks_from_config()` を呼びません。startup 時に registry を build し、その snapshot を参照します。

流れ:

1. startup lifecycle で `refresh_task_registry()` を実行
2. `load_task_collection_from_config()` から `Collection` を構築
3. API 用 metadata と `task_name -> Task` index を snapshot 化
4. `GET /tasks` と `POST /tasks/{task_name}/run` はその snapshot を利用

### 手動 refresh

registry は API server の process ごとの module global です。task 定義を変更した後は
**API server を再起動** して registry を build し直します。

```bash
uv run invoke tasks.refresh-registry
```

`tasks.refresh-registry` は CLI 側の別 process で registry を build し直して task 数を表示する
だけで、稼働中の API server の registry は更新しません。

## 許可される package prefix

loader は、次の prefix のいずれかで始まる package だけを import します。

- 組み込み: `fast_domain.` / `src.` / `app.` / `myapp.` / `tasks` / `tests.`
- `config.allowed_package_prefixes` に追加した prefix
  (既定は `{"fast_domain."}`。組み込み prefix に加えて有効になる)

範囲外の package は import されません。loader は、範囲外の package を、`ModuleNotFoundError`
などの import 失敗と同じ discovery の失敗として扱います。失敗したときの動作は、下で説明する
`config.discovery_strict` で決まります。下流 project の package は `config_hook` で prefix を
追加します。

```python
def hook_config(config):
    config.allowed_package_prefixes.add("myproject.")
    config.tasks.task_packages = "myproject.tasks"
    return config
```

`config.discovery_strict` の既定値は `False` です。この場合、loader は失敗した package または
module ごとに `Failed to import task package '<名前>': ...` を error log に記録して、読み込みを
続けます。範囲外の package では、この log に
`ValueError: Security: Package '<名前>' is not in allowed list.` が入り、その package の task は
読み込まれません。CLI と API は、読み込めた task だけで起動します。`True` にすると、
全ての失敗を含む `DiscoveryStrictError` が送出され、CLI の task 読み込み（`invoke --list` を含む）と
API registry の起動が失敗します。CI の `CONFIG_HOOK` では `config.discovery_strict = True` を
推奨します。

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
- loader の組み込み prefix または `config.allowed_package_prefixes` に合う package か
  ([許可される package prefix](#許可される-package-prefix) 参照)

### task 名の衝突

module ごとに namespace が分かれるため、別 module に同じ関数名の task があっても衝突しません。

```python
# myapp/tasks/db.py         -> db.migrate
@task
def migrate(c):
    pass


# myapp/tasks/schema.py     -> schema.migrate
@task
def migrate(c):
    pass
```

衝突するのは、複数の `task_packages` に同じ module basename (例: `a/tasks/db.py` と
`b/tasks/db.py`) があり、同じ task 名になる場合です。namespace は merge され、後から追加された
task が先の task を置き換えます。

対策:

- module 名または関数名を分ける
- sub-package で namespace を分ける

## パフォーマンスと cache

- CLI は都度ローダーで task collection を組み立てる
- API は startup 時 build の registry を再利用する
- task 定義変更後は API server を再起動する (`tasks.refresh-registry` は稼働中の API server を更新しない)
- module 単位の task load ログは `DEBUG` で出力される

## 関連ガイド

- [Invoke タスク機能ガイド](./README.md)
- [Invoke API ガイド](./api.md)
- [設定ガイド](./configuration.md)

## Duplicate task exports

The loader collects a public `invoke.Task` only from the module that declares
its task function. Re-exporting a task from a package `__init__.py` or a
convenience module does not create another CLI, API, cron, random, on-demand,
or worker task name.

Use the task's declaring module and its normal namespace as its canonical name.
Distinct task objects may use the same function name when they are declared in
different modules.

When a module deliberately creates a `Task` around a callable declared in a
different module, it must set the task object's
`__fast_domain_declaring_module__` attribute to its own module name.
