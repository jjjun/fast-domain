# Arq Registry / `arq_defs` Guide

`fast-domain` の Arq worker は正準では
`fast_domain.arq.worker.WorkerSettings` を起動します。
この worker は `config.get_arq_definition_packages()` で解決した
`*.arq_defs` module を読み込み、`register_arq(registry)` から
job / cron を集約して最終 `WorkerSettings` を組み立てます。

この guide では、consumer project を含めた Arq 登録方法と、
invoke `@task(..., arq_cron=...)` を cron に載せる方法を説明します。

## 前提

- `config.tasks.task_packages` に task package が設定されている
- Arq worker は `poetry run invoke tasks.worker-start` または
  `poetry run invoke tasks.worker-start-no-cron` で起動する
- `worker_module` の正準値は `fast_domain.arq.worker.WorkerSettings`
  で、[`src/fast_domain/arq/config.py`](../../../src/fast_domain/arq/config.py)
  の default として設定されている

## 全体の流れ

1. `config.get_task_packages()` で task package を解決する
2. 各 package に対して `.arq_defs` を付けた module path を組み立てる
3. 各 `arq_defs` module の `register_arq(registry)` を呼ぶ
4. `registry.job(...)` / `registry.cron(...)` で定義を集約する
5. builder が最終 `WorkerSettings` を作る

例:

- `fast_domain.assets.tasks` -> `fast_domain.assets.tasks.arq_defs`
- `my_project.tasks` -> `my_project.tasks.arq_defs`

## `register_arq(registry)`

`register_arq(registry)` は、その module が提供する Arq 定義を
worker registry に登録するための明示インターフェースです。

```python
async def rebuild_index_job(ctx):
    ...


async def nightly_cleanup_job(ctx):
    ...


def register_arq(registry):
    registry.job(rebuild_index_job)
    registry.cron(nightly_cleanup_job, hour=3, minute=0)
```

この方式では import side effect に依存せず、どの module が何を登録するかを
`register_arq()` に閉じ込められます。

## `registry` API

最小 API は次です。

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

- `func`: async 関数
- `name`: job 名。既定では関数名
- `timeout`: Arq job timeout
- `max_tries`: Arq retry 回数

### `registry.cron(...)`

cron 実行対象を登録します。

```python
registry.cron(nightly_cleanup_job, hour=3, minute=0)
registry.cron(refresh_cache_job, minute=15, timeout=120, max_tries=1)
```

引数:

- `func`: async 関数
- `name`: job 名。既定では関数名
- `hour`: 実行 hour
- `minute`: 実行 minute
- `timeout`: Arq job timeout
- `max_tries`: Arq retry 回数

## 命名と重複

- job 名の既定は関数名
- 同名 job が重複した場合は fail-fast
- `cron` に登録した関数も worker 実行対象として builder が扱う

例:

```python
def register_arq(registry):
    registry.job(job_a, name="shared")
    registry.cron(job_b, name="shared", minute=0)  # error
```

## `arq_defs` の解決ルール

正準では `config.get_arq_definition_packages()` が次の順で module を解決します。

1. `config.arq.definition_packages`
2. `config.get_task_packages()` の各 package に `.arq_defs` を付けたもの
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

module 名は現状 `arq_defs` で固定です。

## consumer project の最小例

### `config_hook.py`

```python
def hook_config(config):
    config.tasks.enable = True
    config.arq.enable = True
    config.tasks.task_packages = "my_project.tasks"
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

cron を無効にしたい場合:

```bash
poetry run invoke tasks.worker-start-no-cron
```

## invoke `@task(..., arq_cron=...)`

invoke task と統合するのは、現状では cron のみです。
job 全般は `enqueue_job()` と引数設計が絡むため、この guide の対象外です。

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 3, "minute": 0})
def nightly_cleanup(c):
    print("cleanup")
```

`arq_cron` で使えるキー:

- `name`
- `hour`
- `minute`
- `timeout`
- `max_tries`

### invoke task cron を Arq に登録する

invoke task 側の metadata は、そのままでは worker に載りません。
`arq_defs.py` で `register_invoke_task_crons(...)` を使って、
task package 内の `arq_cron` 付き task を `registry.cron(...)` に橋渡しします。

```python
from fast_domain.arq.invoke_bridge import register_invoke_task_crons


def register_arq(registry):
    register_invoke_task_crons(registry, package_names=["my_project.tasks"])
```

この helper は次を行います。

1. task package から invoke task を列挙する
2. `arq_cron` metadata を持つ task だけを対象にする
3. invoke task を Arq 用 async wrapper に変換する
4. `registry.cron(...)` に登録する

## job と task cron を併用する例

consumer project で最も現実的なのは、
「queue-driven な job」と「運用用の定期 task」を同じ `arq_defs.py` で併用する形です。

```python
from fast_domain.arq.invoke_bridge import register_invoke_task_crons
from fast_domain.invoke import task


async def rebuild_search_index_job(ctx, tenant_id: int):
    ...


@task(track=True, arq_cron={"hour": 2, "minute": 30})
def cleanup_old_exports(c):
    ...


def register_arq(registry):
    registry.job(rebuild_search_index_job)
    register_invoke_task_crons(registry, package_names=["my_project.tasks"])
```

この形では責務が明確です。

- `rebuild_search_index_job`
  - 外から enqueue される通常 job
- `cleanup_old_exports`
  - 手動実行もできる定期メンテ task

## `fast_domain` 本体の例

### built-in invoke task cron

組み込み task 用の bridge 登録は
[`src/fast_domain/tasks/arq_defs.py`](../../../src/fast_domain/tasks/arq_defs.py)
にあります。

### assets の使い分け

assets は、通常 job と task cron の責務分離の具体例です。

- [`src/fast_domain/assets/tasks/arq_defs.py`](../../../src/fast_domain/assets/tasks/arq_defs.py)
  - `verify_asset_job` を通常 Arq job として登録
  - assets task package の `arq_cron` 付き task を bridge 登録
- [`src/fast_domain/assets/tasks/assets.py`](../../../src/fast_domain/assets/tasks/assets.py)
  - `verify_failed_assets`
  - `verify_stale_assets`

この split は次の考え方に基づきます。

- `verify_asset_job`
  - 個別 asset を対象に enqueue される
  - job のままが自然
- `verify_failed_assets`
  - 定期メンテ処理
  - task cron に向いている
- `verify_stale_assets`
  - 定期メンテ処理
  - task cron に向いている

## 現時点の制約

- `arq_job` / `arq_cron` decorator は未実装
- invoke task と統合するのは cron のみ
- `arq_defs` module 名は固定
- job 名の既定は関数名
- 重複 job 名は fail-fast

## よくある失敗

### `arq_defs.py` を置いていない

`task_packages` を設定していても、その package 配下に `arq_defs.py` がなければ
Arq 定義は読み込まれません。

### `register_arq(registry)` を定義していない

module が import されても `register_arq()` がなければ、その module は
Arq 定義 module として扱われません。

### invoke task に `arq_cron` を付けただけで満足している

`@task(..., arq_cron=...)` だけでは worker には載りません。
必ず `arq_defs.py` で `register_invoke_task_crons(...)` を呼んでください。

### `tasks.enable` を無効にしている

invoke task package を `config.get_task_packages()` から解決するため、
invoke task cron を載せたいなら task package 側が解決対象に入る必要があります。

## 関連ガイド

- [Arq Guide](./README.md)
- [Arq Integration](./arq_integration.md)
- [Invoke Guide](../invoke/README.md)
- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Assets Guide](../assets/README.md)
