# Arq Registry / `arq_defs` Guide

`fast-domain` の Arq worker は正準では
`fast_domain.arq.worker.WorkerSettings` を起動します。
この worker は `config.get_arq_definition_packages()` で解決した
Arq definition module を読み込み、`register_arq(registry)` から
job / cron を集約して最終 `WorkerSettings` を組み立てます。

この guide では、consumer project を含めた Arq 登録方法と、
invoke `@task(..., arq_cron=...)` / `@task(..., arq_job=...)` を
worker build 側で解決する方法を説明します。
Redis 起動や worker 運用導線は [Arq Integration](./arq_integration.md) と
[Redis Docker](./redis_docker.md) を参照してください。

## 前提

- `config.tasks.task_packages` に task package が設定されている
- 通常 Arq job を追加する場合は `config.arq.definition_packages` で
  Arq definition module が解決される
- `worker_module` の正準値は `fast_domain.arq.worker.WorkerSettings`
  で、[`src/fast_domain/arq/config.py`](../../../src/fast_domain/arq/config.py)
  の default として設定されている

## 全体の流れ

1. `config.get_arq_definition_packages()` で Arq definition packages を解決する
2. 各 definition module の `register_arq(registry)` を呼ぶ
3. `config.get_arq_task_packages()` から `arq_cron` 付き / `api_enabled=True` の invoke task を自動収集する
4. `registry.job(...)` / `registry.cron(...)` で定義を集約する
5. builder が最終 `WorkerSettings` を作る

builder は、解決された task package から `arq_random` の planner cron と遅延実行 job も登録します。
組み込みの `tasks.cleanup-task-logs` は、その task package が解決されると UTC で毎日 12:06 に実行されます。
`config.tasks.enable_stale_task_reconciliation` が有効な場合は、
`tasks.reconcile-stale-task-logs` が 5 分ごとに実行されます。worker の cron は、
ホストのタイムゾーンに関係なく UTC で評価されます。

`config.tasks.enable` が有効な場合は、組み込み repom task package から
`repom.backup` (毎日 12:00 UTC、timeout 900 秒) と
`repom.master-data-sync` (毎日 12:02 UTC) も登録されます。

例:

- `fast_domain.assets.arq.arq_defs`
- `my_project.arq.arq_defs`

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
registry.job(
    func,
    *,
    name=None,
    timeout=None,
    max_tries=None,
    scheduled_origin=False,
)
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
- `scheduled_origin`: `scheduled_origin=True` で登録した job は、cron を無効にして起動した worker から除外される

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

## Arq definition package の解決ルール

正準では `config.get_arq_definition_packages()` が次の順で module を解決します。

1. `config.arq.definition_packages`
2. feature declaration 側の Arq definition packages
3. 重複は除外

例:

```python
config.arq.definition_packages = ["custom.arq_defs"]
```

解決結果:

```python
[
    "custom.arq_defs",
    "fast_domain.assets.arq.arq_defs",
]
```

組み込み feature では `arq_defs` 命名を使いますが、
解決は task package 推測ではなく explicit package ベースです。

consumer project でも同様に、通常 Arq job は
`config.arq.definition_packages` に explicit に載せるのが正準です。

## invoke cron package の解決ルール

invoke task cron の自動登録対象は `config.get_arq_task_packages()` です。
現行実装では、これは `config.get_task_packages()` と連動します。

つまり既定の worker では次が成立します。

1. task package を `config.tasks.task_packages` で解決する
2. その package にある invoke task を列挙する
3. `arq_cron` metadata を持つものだけを cron 登録する

この guide では、この coupling を現行 worker の正準挙動として扱います。

## consumer project の最小例

### 推奨ディレクトリ構成

consumer project でも、責務を次のように分けるのが正準です。

```text
my_project/
  arq/
    __init__.py
    arq_defs.py
  tasks/
    __init__.py
    maintenance.py
```

- `my_project.tasks`
  - invoke task / CLI / API 用 task
- `my_project.arq.arq_defs`
  - `register_arq(registry)` を持つ通常 Arq job 定義

`@task(..., arq_cron=...)` を付けた invoke task は、
`my_project.tasks` に置くだけで既定の worker cron 対象になります。

### `config_hook.py`

```python
def hook_config(config):
    config.tasks.enable = True
    config.arq.enable = True
    config.tasks.task_packages = "my_project.tasks"
    config.arq.definition_packages = "my_project.arq.arq_defs"
    return config
```

### `my_project/arq/arq_defs.py`

```python
async def sync_catalog_job(ctx):
    print("sync catalog")


async def nightly_cleanup_job(ctx):
    print("cleanup")


def register_arq(registry):
    registry.job(sync_catalog_job, timeout=120, max_tries=2)
    registry.cron(nightly_cleanup_job, hour=2, minute=30)
```

## invoke `@task(..., arq_cron=...)`

invoke task と Arq cron の統合は、`arq_cron` metadata で行います。
通常 Arq job 全般は `enqueue_job()` と引数設計が絡むため、この section の対象外です。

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
- `parameters`: 任意。task 引数として渡す dict

長時間 cron task では `timeout` を明示してください。
`arq_cron` で `timeout` または `max_tries` を省略した場合は、まず `arq_job` の同じ設定値が使われます。
各設定値が `arq_cron` と `arq_job` のどちらにもない場合に限り、Arq の既定値が使われます。

## invoke `@task(..., arq_job=...)`

`@task(api_enabled=True)` の task は、API async 実行用の on-demand job としても自動登録されます。

```python
from fast_domain.invoke import task


@task(
    track=True,
    api_enabled=True,
    arq_job={"timeout": 900, "max_tries": 1},
)
def rebuild_catalog(c, limit=100):
    ...
```

`arq_job` で使えるキー:

- `timeout`
- `max_tries`

この metadata は `register_invoke_task_jobs()` が読み取り、
`registry.job(..., timeout=..., max_tries=...)` に渡します。
未指定時は Arq の既定 timeout / retry に依存します。

### invoke task を Arq に登録する

invoke task 側の metadata は、worker build 時に自動で worker に載ります。
対象は `config.get_arq_task_packages()` で解決される task package です。
現行の既定では、これは `config.get_task_packages()` と連動します。

つまり consumer project では、通常は追加設定なしで次が成立します。

1. `config.tasks.task_packages = "my_project.tasks"` を設定する
2. task package に `@task(..., arq_cron=...)` または `@task(api_enabled=True, arq_job=...)` を書く
3. worker を起動する

通常 Arq job が必要なときだけ、別途 `config.arq.definition_packages` と
`my_project.arq.arq_defs` を追加します。

この helper は次を行います。

1. task package から invoke task を列挙する
2. `arq_cron` metadata を持つ task を cron 対象にする
3. `api_enabled=True` の task を on-demand job 対象にする
4. invoke task を Arq 用 async wrapper に変換する
5. `registry.cron(...)` / `registry.job(...)` に登録する

## job と task cron を併用する例

consumer project で最も現実的なのは、
「queue-driven な job」と「運用用の定期 task」を同じ task package で併用する形です。

invoke task は task package に置きます。`register_arq(registry)` は
`config.get_arq_definition_packages()` が返す module に対してのみ呼び出され、task package に含まれるだけでは
呼び出されません。definition module は、上記のように `config.arq.definition_packages` で設定します。

```python
# my_project/tasks/maintenance.py
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 2, "minute": 30})
def cleanup_old_exports(c):
    ...
```

```python
# my_project/arq/arq_defs.py
async def rebuild_search_index_job(ctx, tenant_id: int):
    ...


def register_arq(registry):
    registry.job(rebuild_search_index_job)
```

この形では責務が明確です。

- `rebuild_search_index_job`
  - 外から enqueue される通常 job
- `cleanup_old_exports`
  - 手動実行もできる定期メンテ task

## `fast_domain` 本体の例

### assets の使い分け

assets は、通常 job と task cron の責務分離の具体例です。

- [`src/fast_domain/assets/arq/arq_defs.py`](../../../src/fast_domain/assets/arq/arq_defs.py)
  - `verify_asset_job` を通常 Arq job として登録
- [`src/fast_domain/assets/tasks/assets/`](../../../src/fast_domain/assets/tasks/assets/)
  - `assets.verify-failed`

この split は次の考え方に基づきます。

- `verify_asset_job`
  - 個別 asset を対象に enqueue される
  - job のままが自然
- `assets.verify-failed`
  - 定期メンテ処理
  - task cron に向いている

## 現時点の制約

- `arq_job` は invoke task の on-demand job metadata であり、通常 Arq job 全般の decorator ではない
- `arq_cron` は invoke task の cron metadata であり、通常 Arq cron 全般の decorator ではない
- `config.arq.definition_packages` には任意の dotted module path を指定でき、
  `register_arq(registry)` は `config.get_arq_definition_packages()` で解決された module に対してのみ呼び出される
- job 名の既定は関数名
- 重複 job 名は fail-fast

## よくある失敗

### `arq_defs.py` を置いていない

`config.arq.definition_packages` に設定した module が存在しないと、worker は起動しません。
worker の registry を組み立てる `fast_domain.arq.worker_builder.build_registry()` が、
その module を import するときに `ModuleNotFoundError` で失敗するためです。
この失敗は `discovery_strict` の値に関係なく起こります。
通常 Arq job の登録は、`@task(..., arq_cron=...)` の自動登録とは別経路です。

### `register_arq(registry)` を定義していない

module が import されても `register_arq()` がなければ、その module は
Arq 定義 module として扱われません。

### task package が解決対象に入っていない

`@task(..., arq_cron=...)` は自動登録されますが、
対象は `config.get_arq_task_packages()` で解決された task package だけです。
cron を載せたい task package がそこに含まれていることを確認してください。

### `tasks.enable` を無効にしている

invoke task package を `config.get_arq_task_packages()` から解決するため、
invoke task cron を載せたいなら task package 側が解決対象に入る必要があります。

`tasks.enable` は feature declaration が追加する組み込み task package の有効・無効を制御します。
明示的に `config.tasks.task_packages` に設定した project package は引き続き解決されるため、
`tasks.enable` が `false` でも、その package の invoke cron は登録されることがあります。

## Worker lifecycle log parsing

`InvokeJobRefResolver.from_registry(build_registry())` は worker registry に登録された
invoke task、native job、native cron を解決します。`build_registry()` は arq definition
module を import して model を読み込み、`discovery_strict` が有効な場合は worker と同じ
discovery failure を送出します。native job は `native`、native cron は `native_cron` kind
で解決されます。

`WorkerTaskCounts.kind` は invoke row では `invoke`（既定値）、native row では `native`
です。

`fast_domain.arq` は arq worker の lifecycle log を解析する API を提供します。
job ref の形は登録方法によって異なります。

- API job: `<job_id>:invoke_task:<task>`
- random job: `<task>:<window_key>:<index>:invoke_random_task:<task>`
- random planner cron: `invoke_random_planner:<task>`
- cron: `arq_cron["name"]`。未指定なら task name

`parse_worker_log_line(line)` は start、completion、failure、retry、abort の
`WorkerLogEvent` を返し、worker lifecycle line でない場合は `None` を返します。
`InvokeJobRefResolver.from_tasks(tasks)` は登録済み task から ref を解決し、
`summarize_worker_lifecycle(lines, resolver)` は task ごとの lifecycle 数を集計します。
resolver には、たとえば
`build_task_registry().tasks_by_name.items()` を渡せます。

line format と lifecycle marker は arq 0.28 に基づいています。arq の pin を
更新するときは、実 worker 出力を使う `tests/unit_tests/arq/test_worker_log.py`
の golden test も確認してください。

## 関連ガイド

- [Arq Guide](./README.md)
- [Arq Integration](./arq_integration.md)
- [Invoke Guide](../invoke/README.md)
- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Assets Guide](../assets/README.md)
