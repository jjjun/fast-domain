# Arq Registry / `arq_defs` Guide

`fast-domain` の Arq worker は、正準では
`fast_domain.arq.worker.WorkerSettings` を起動します。

この worker は、各 feature / consumer project が提供する
`arq_defs` module を読み込み、`register_arq(registry)` で宣言された
job / cron を集約して最終 `WorkerSettings` を組み立てます。

このページでは、consumer project が Arq job / cron を追加するための
最小構成と制約を説明します。

## 前提

まず次を確認してください。

- `config.tasks.task_packages` に task package が設定されている
- Arq worker の正準起動導線を使っている
  - `poetry run invoke tasks.worker-start`
  - `poetry run invoke tasks.worker-start-no-cron`

既定の worker module は次です。

```python
config.arq.worker_module = "fast_domain.arq.worker.WorkerSettings"
```

## 全体像

Arq 定義は次の流れで読み込まれます。

1. `config.get_task_packages()` で task package を解決する
2. 各 task package に `.arq_defs` を付けた module 名を作る
3. `register_arq(registry)` があれば呼び出す
4. `registry` が job / cron 定義を集める
5. builder が最終 `WorkerSettings` を作る

例:

- `my_project.tasks`
  - `my_project.tasks.arq_defs`
- `fast_domain.assets.tasks`
  - `fast_domain.assets.tasks.arq_defs`

## 最小構成

### 1. task package を設定する

```python
def hook_config(config):
    config.tasks.task_packages = "my_project.tasks"
    return config
```

複数 package の場合:

```python
def hook_config(config):
    config.tasks.task_packages = [
        "my_project.tasks",
        "shared.tasks",
    ]
    return config
```

### 2. `arq_defs.py` を作る

`task_packages` で指定した package 配下に `arq_defs.py` を作成します。

例:

```python
async def rebuild_index_job(ctx):
    ...


async def nightly_cleanup_job(ctx):
    ...


def register_arq(registry):
    registry.job(rebuild_index_job)
    registry.cron(nightly_cleanup_job, hour=3, minute=0)
```

### 3. worker を起動する

```bash
poetry run invoke tasks.worker-start
```

cron を無効にしたい場合:

```bash
poetry run invoke tasks.worker-start-no-cron
```

## `register_arq(registry)` の役割

`register_arq(registry)` は、その module が提供する job / cron を
worker registry に登録するための正準インターフェースです。

最小例:

```python
def register_arq(registry):
    registry.job(sync_job)
    registry.cron(report_job, hour=1, minute=30)
```

この関数では、import side effect ではなく明示的に登録します。
これにより、module 境界が分かりやすくなり、障害解析もしやすくなります。

## `registry` API

現行の最小 API は次です。

```python
registry.job(func, *, name=None, timeout=None, max_tries=None)
registry.cron(func, *, name=None, hour=None, minute=None, timeout=None, max_tries=None)
```

### `registry.job(...)`

通常の Arq job を登録します。

```python
registry.job(rebuild_index_job)
registry.job(send_mail_job, timeout=60, max_tries=3)
```

引数:

- `func`
  - async 関数
- `name`
  - job 名。省略時は関数名
- `timeout`
  - Arq job timeout
- `max_tries`
  - Arq retry 上限

### `registry.cron(...)`

cron 実行対象の job を登録します。

```python
registry.cron(nightly_cleanup_job, hour=3, minute=0)
registry.cron(refresh_cache_job, minute=15, timeout=120, max_tries=1)
```

引数:

- `func`
  - async 関数
- `name`
  - job 名。省略時は関数名
- `hour`
  - 実行 hour
- `minute`
  - 実行 minute
- `timeout`
  - Arq job timeout
- `max_tries`
  - Arq retry 上限

## 命名規則

### 既定の job 名

job 名は、既定では **関数名** です。

```python
async def rebuild_index_job(ctx):
    ...


def register_arq(registry):
    registry.job(rebuild_index_job)
```

この場合の job 名は `rebuild_index_job` です。

enqueue 側ではこの文字列名を使います。

```python
redis = await get_redis_pool()
await redis.enqueue_job("rebuild_index_job")
```

### 重複時の挙動

同じ job 名が別関数で重複した場合は **fail-fast** です。

```python
def register_arq(registry):
    registry.job(job_a, name="shared")
    registry.cron(job_b, name="shared", minute=0)  # error
```

同じ関数を job と cron の両方に載せること自体は許可されます。

## `arq_defs` の解決ルール

正準では、`config.get_arq_definition_packages()` が
Arq 定義 module 一覧を解決します。

現行ルール:

1. `config.arq.definition_packages` を先に追加
2. `config.get_task_packages()` の各 package に `.arq_defs` を足す
3. 重複は除外

例:

```python
config.arq.definition_packages = ["custom.arq_defs"]
config.tasks.task_packages = ["my_project.tasks", "shared.tasks"]
```

解決結果:

```python
[
    "custom.arq_defs",
    "my_project.tasks.arq_defs",
    "shared.tasks.arq_defs",
]
```

`arq_defs` という module 名は現時点では固定です。

## consumer project の最小例

### `config_hook.py`

```python
def hook_config(config):
    config.tasks.enable = True
    config.arq.enable = True
    config.tasks.task_packages = "my_project.tasks"
    config.arq.worker_module = "fast_domain.arq.worker.WorkerSettings"
    return config
```

### `my_project/tasks/arq_defs.py`

```python
async def sync_catalog_job(ctx):
    print("sync catalog")


async def nightly_cleanup_job(ctx):
    print("cleanup")


def register_arq(registry):
    registry.job(sync_catalog_job, timeout=120, max_tries=2)
    registry.cron(nightly_cleanup_job, hour=2, minute=30)
```

### 起動

```bash
poetry run invoke tasks.worker-start
```

## fast-domain 組み込み feature との関係

fast-domain 本体の `assets` も同じ仕組みを使います。

- `fast_domain.assets.tasks.arq_defs`
- `register_arq(registry)`

つまり consumer project は、独自の custom `WorkerSettings` を書くのではなく、
fast-domain と同じ方式で `arq_defs.py` を追加していくのが正準です。

## 現時点の制約

- decorator ベースの `arq_job` / `arq_cron` は未実装
- `cron_enabled` は global flag
- `arq_defs` module 名は固定
- job 名は関数名既定
- job 名重複は fail-fast

## よくある失敗

### `arq_defs.py` を置いていない

`task_packages` を設定しても、`arq_defs.py` が存在しなければ
その package から Arq 定義は追加されません。

### `register_arq(registry)` を定義していない

module が import されても、`register_arq()` がなければ
その module はスキップされます。

### job 名が衝突している

別 module で同じ job 名を使うと build 時に失敗します。

### `tasks.worker-start*` 以外の独自起動を使っている

正準導線から外れると、意図した `worker_module` や `cron_enabled` が
反映されないことがあります。

## 関連資料

- [Arq Guide](./README.md)
- [Arq Integration](./arq_integration.md)
- [Invoke Guide](../invoke/README.md)
- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
