# Arq Integration

`fast-domain` の Arq integration は、主に次の 3 層で構成されます。

1. Redis bootstrap
2. Arq worker 起動
3. FastAPI 側の Redis pool / enqueue 利用

加えて、現在は `assets` の job / cron と、
invoke `@task(..., arq_cron=...)` を worker build 時に自動で cron に載せる仕組みを持ちます。

## 主要ファイル

- [`src/fast_domain/arq/`](../../../src/fast_domain/arq)
- [`src/fast_domain/arq/tasks/tasks.py`](../../../src/fast_domain/arq/tasks/tasks.py)
- [`src/fast_domain/arq/worker.py`](../../../src/fast_domain/arq/worker.py)
- [`src/fast_domain/arq/invoke_bridge.py`](../../../src/fast_domain/arq/invoke_bridge.py)
- [`src/fast_domain/assets/arq/arq_defs.py`](../../../src/fast_domain/assets/arq/arq_defs.py)

## 設定

Arq の主要設定は `ArqConfig` にあります。

| key | type | description |
|---|---|---|
| `enable` | `bool` | Arq integration を有効にする |
| `redis_docker_auto_start` | `bool` | worker 起動時に Redis Docker bootstrap を試みる |
| `redis_docker_start_timeout` | `int` | Redis bootstrap の待機秒数 |
| `worker_module` | `str` | Arq CLI が import する `WorkerSettings` path |
| `definition_packages` | `str / list[str] / None` | Arq definition packages を選択する |

正準の `worker_module` は
`fast_domain.arq.worker.WorkerSettings` です。
これは [`src/fast_domain/arq/config.py`](../../../src/fast_domain/arq/config.py)
の default として定義されています。
Redis 接続値は `repom.config.config.redis` から取得します。

## worker 起動

通常は invoke task から起動します。

```bash
uv run invoke tasks.worker-start
uv run invoke tasks.worker-start-no-cron
```

意味:

- `tasks.worker-start`
  - 既定の `worker_module` を使う
  - 既定で cron 有効の worker として起動する
  - `FAST_DOMAIN_ARQ_CRON_ENABLED=1` を設定して起動する
  - 必要なら Redis bootstrap を試みる
- `tasks.worker-start-no-cron`
  - cron を無効にして起動する
  - Redis bootstrap の流れは同じ

直接 Arq CLI を使う場合の例:

```bash
uv run arq fast_domain.arq.worker.WorkerSettings
```

When using the Arq CLI directly, `FAST_DOMAIN_ARQ_CRON_ENABLED` controls the
worker launch mode. Unset or truthy values (`1`, `true`, `yes`, `on`) enable
cron. False values (`0`, `false`, `no`, `off`) disable cron. Invalid values fail
startup with `ValueError`.

In no-cron mode (`FAST_DOMAIN_ARQ_CRON_ENABLED=0`), the worker does not schedule
or execute scheduled-origin work. This includes fixed `arq_cron` invoke tasks
and deferred `arq_random` execution jobs that were already queued by a planner
cron. API/on-demand jobs for tasks declared with `api_enabled=True` remain
registered.

invoke task `tasks.worker-start` では、`--worker-module` と `--cron-enabled` を指定して
起動設定を上書きできます。例:

```bash
uv run invoke tasks.worker-start \
  --worker-module my_project.arq.worker.WorkerSettings \
  --cron-enabled false
```

## Production worker launcher

Production deployments can use the `fast-domain-arq-worker` console script. It
starts the configured worker in a separate process group, mirrors child output
to the launcher's stdout for systemd journaling, and writes it to daily logs
under `<data_path>/logs/arq-worker`. Logs roll over at midnight and are pruned
to the configured retention count, which defaults to 30 days. The launcher
forwards stop signals before killing the process group after the drain timeout.
Override the worker module, disable cron, choose a log directory, or set log
retention with `--module`, `--no-cron`, `--log-dir`, and
`--log-retention-days`. The default drain timeout is 30 seconds.
Mirrored and persisted worker output is passed through the shared redaction
rules. Secrets must still not be passed as task parameters because the worker
process receives those parameters unredacted.

The stdout mirror is best effort and never ends worker supervision. Characters
that the stdout encoding cannot represent (for example arq's arrow markers on
a piped Windows stdout with a cp932 locale) are replaced with `?` in the
mirror only; the daily log keeps the original UTF-8 text. If writing to stdout
fails with an `OSError` or `ValueError` (for example `BrokenPipeError` after
the consumer exits), the launcher logs one warning, stops mirroring, and keeps
appending to the daily log, forwarding stop signals, and enforcing the drain
timeout. Any other failure that escapes the output loop, such as an error in
the daily log handler, is treated as a stop request: the launcher signals the
worker, waits up to the drain timeout, kills the process group if it is still
running, and then re-raises the error. Signal handlers stay installed until the
worker has exited.

Example systemd unit:

```ini
[Unit]
Description=fast-domain Arq worker
After=network.target

[Service]
Type=simple
WorkingDirectory=/path/to/fast-domain
ExecStart=/path/to/fast-domain/.venv/bin/fast-domain-arq-worker --drain-timeout 30
KillSignal=SIGTERM
TimeoutStopSec=35s
SuccessExitStatus=143
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Set `TimeoutStopSec` to at least the configured `--drain-timeout`; the example
allows five additional seconds for the parent process to finish shutdown.

## worker の組み立て

`fast_domain.arq.worker.WorkerSettings` は固定の巨大 class ではなく、
builder entrypoint です。

内部では次を行います。

0. worker build 前に `load_models(context="arq_worker")` を試みる
1. `config.get_arq_definition_packages()` で Arq definition modules を解決する
2. 各 `arq_defs` の `register_arq(registry)` を呼ぶ
3. `config.get_arq_task_packages()` から `arq_cron` 付き invoke task を自動登録する
4. registry / builder で最終 `WorkerSettings` を生成する

解決された task package から、`arq_random` の planner cron と、planner が登録する遅延実行 job も
登録されます。`config.tasks.enable_stale_task_reconciliation` が有効な場合は、5 分ごとに実行する
`tasks.reconcile-stale-task-logs` cron が追加されます。組み込みの `tasks.cleanup-task-logs` は、
その task package が解決されると毎日 12:06 に実行されます。cron はホストのタイムゾーンに関係なく
UTC で評価されます。

`config.tasks.enable` が有効な場合は、組み込み repom task package から
`repom.backup` (毎日 12:00 UTC、timeout 900 秒) と
`repom.master-data-sync` (毎日 12:02 UTC) も登録されます。

この guide では「worker がどう動くか」の概要だけを扱います。
`register_arq(registry)` や consumer project 側の拡張方法は
[Arq Registry / `arq_defs` Guide](./arq_registry_and_defs.md) を参照してください。

## built-in job / cron

現状の built-in 登録は主に次です。

- `fast_domain.assets.arq.arq_defs`
  - `verify_asset_job` を通常 Arq job として登録
- task packages resolved by `config.get_arq_task_packages()`
  - `arq_cron` 付き invoke task を自動で cron 登録

`cron_jobs` are enabled by the worker launch mode. `tasks.worker-start` launches
with cron enabled, and `tasks.worker-start-no-cron` launches with cron disabled.
When cron is disabled, scheduled-origin execution functions are also omitted
from `WorkerSettings.functions`, so already queued scheduled jobs are rejected by
Arq instead of running on the no-cron worker.

## assets の使い分け

assets は、job と task cron の責務分離の具体例です。

- `verify_asset_job`
  - 個別 asset を対象に queue される
  - application code から `enqueue_job("verify_asset_job", asset_id=...)` で使う
  - 通常 Arq job のまま
- `assets.verify-failed`
  - 失敗済みレコードの定期再確認
  - invoke task + `arq_cron`

この split により、定期メンテ処理は task としても手動実行でき、
個別 queue 処理は job として明示的に残せます。

consumer project でも同じ考え方を取ります。
通常 Arq job は `config.arq.definition_packages` に寄せ、
運用用の定期処理は task package 上の `@task(..., arq_cron=...)` に寄せます。

## invoke task との統合

invoke task と Arq の統合は、cron と on-demand job の 2 つがあります。

### cron（定期実行）

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 3, "minute": 0})
def nightly_cleanup(c):
    print("cleanup")
```

`arq_cron` metadata を worker cron 登録へ橋渡しするのが
[`src/fast_domain/arq/invoke_bridge.py`](../../../src/fast_domain/arq/invoke_bridge.py)
の `register_invoke_task_crons()` です。

長時間 cron task では `timeout` を明示してください。

```python
@task(
    track=True,
    arq_cron={"hour": 3, "minute": 0, "timeout": 900, "max_tries": 1},
)
def nightly_cleanup(c):
    print("cleanup")
```

`arq_cron` で `timeout` または `max_tries` を省略した場合は、まず `arq_job` の同じ設定値が使われます。
各設定値が `arq_cron` と `arq_job` のどちらにもない場合に限り、Arq の既定値が使われます。
`arq_cron` は、各 scheduled run に task 引数として渡す任意の `parameters` dict も受け付けます。

### on-demand job（API 非同期実行）

`@task(api_enabled=True)` のタスクは、worker build 時に on-demand job としても自動登録されます。
API の `POST /tasks/{task_name}/run?mode=async` を呼ぶと、arq worker に enqueue されます。

```python
@task(track=True, api_enabled=True)
def backup(c, destination="/tmp/backup"):
    c.run(f"echo backup to {destination}")
```

登録は `invoke_bridge.py` の `register_invoke_task_jobs()` が行います。
job 名は `invoke_task:{task_name}` の命名規則です。

The worker validates queued kwargs for on-demand and random jobs against the
same task parameter contract as the HTTP API before starting the subprocess.
Invalid on-demand parameters mark the TaskLog as failed; invalid parameters in
either job type return an error result without retrying the job. Random planner
parameters are also validated from schedule metadata during worker registration.

長時間 task では、on-demand job 用の Arq metadata を明示できます。

```python
@task(
    track=True,
    api_enabled=True,
    arq_job={"timeout": 900, "max_tries": 1},
)
def long_running_backup(c):
    c.run("uv run backup-command")
```

`arq_job` で使えるキー:

- `timeout`: Arq job timeout
- `max_tries`: Arq retry 回数

未指定時は Arq の既定 timeout / retry に依存します。
長時間 task を API async 実行する場合は、task ごとに `timeout` を明示してください。

invoke task の本体は subprocess で実行され、設定した timeout は強制適用されます。
timeout 到達時またはキャンセル時には停止要求を送り、猶予期間内に終了しなければ process group を
kill します。長時間 task は小さい batch に分割し、冪等性と再実行可能性を保つ設計にしてください。

### 自動登録

worker build 時に `config.get_arq_task_packages()` を対象として cron / on-demand job が自動登録されるため、
通常は `arq_defs.py` 側で追加の bridge を書く必要はありません。

worker 側の解決モデルや extension point の詳細は
[Arq Registry / `arq_defs` Guide](./arq_registry_and_defs.md) に寄せます。

### worker の追加設定

YouTube ダウンロードのキャンセルに使う job 中断要求を Arq が検知できるよう、worker は
`allow_abort_jobs = True` に設定します。error logging が有効な場合、`on_startup` でログ捕捉を開始し、
`on_shutdown` で停止します。`FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS` を指定すると Arq の `poll_delay` を
秒単位で上書きできます。未指定時は Arq の既定値が使われます。

## FastAPI 側での利用

`config.arq.enable = True` の場合、app lifecycle に次が入ります。

1. Redis bootstrap lifespan
2. Arq pool lifespan

application code からは `get_redis_pool()` で enqueue できます。

```python
from fast_domain.arq import get_redis_pool


async def enqueue_job():
    redis = await get_redis_pool()
    job = await redis.enqueue_job("verify_asset_job", asset_id=1)
    return {"job_id": job.job_id}
```

## 運用の基本

### local / CI

- Redis は `repom.redis.start`
- worker は通常 `tasks.worker-start`
- cron を止めたいときだけ `tasks.worker-start-no-cron`

### production

- Redis は常設
- worker は process manager から起動
- cron を使う worker は `FAST_DOMAIN_ARQ_CRON_ENABLED=1` で起動し、無効化する
  worker は `FAST_DOMAIN_ARQ_CRON_ENABLED=0` で起動する

## テスト

主な関連テスト:

- `tests/unit_tests/arq/test_worker_builder.py`
- `tests/unit_tests/arq/test_invoke_bridge.py`
- `tests/unit_tests/tasks/test_arq_tasks.py`
- `tests/unit_tests/assets/test_arq_worker.py`
- `tests/integration_tests/arq/test_worker_builder_model_preload.py`
- `tests/integration_tests/assets/test_arq_worker_cron_settings.py`
- `tests/integration_tests/invoke/test_arq_cron_bridge.py`

テスト種別の考え方は [Testing Guide](../testing/README.md) を参照してください。

## 関連ガイド

- [Redis Docker](./redis_docker.md)
- [Arq Registry / `arq_defs` Guide](./arq_registry_and_defs.md)
- [Invoke Guide](../invoke/README.md)
- [Assets Guide](../assets/README.md)
- [Arq Documentation](https://arq-docs.helpmanual.io/)
