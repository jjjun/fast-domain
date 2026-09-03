# Invoke TaskLog / Tracking ガイド

このガイドでは、invoke タスク実行時の `TaskLog` 保存と `TrackedExecutor` の挙動を説明します。

API エンドポイントの使い方は [API ガイド](./api.md) を参照してください。

## 概要

`config.tasks.enable_tracking = True` の場合、以下の動作をします：

**CLI 実行**: `load_tasks_from_config()` が返す `TrackedExecutor` が `@task(track=True)` のタスクを `TaskLog` に保存する

**API 実行（同期）**: `execute_invoke_task()` が **全てのタスク** を `TaskLog` に保存する（`@task(api_enabled=True)` 対象）

**API 実行（非同期）**: `enqueue_invoke_task()` が `TaskLog` を `status=queued` で作成し、arq worker に委任する
  - 理由: 外部公開エンドポイントは監査・セキュリティのため常に記録

## 基本設定

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    return config
```

```python
# tasks.py
from invoke import Program
from fast_domain.invoke import load_tasks_from_config

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

## track の意味

```python
from fast_domain.invoke import task


@task
def info(c):
    """記録しないタスク"""
    print("system info")


@task(track=True)
def backup(c):
    """記録するタスク"""
    c.run("uv run backup-command")
```

挙動:

- `@task`
  - `should_track=False`
  - `TaskLog` を保存しない
- `@task(track=True)`
  - `should_track=True`
  - `TaskLog` を作成・更新する

## 保存される情報

`TaskLog` には主に次の情報が入ります。

- `task_name`
- `status` — 実行ステータス（`queued` / `running` / `success` / `error`）
- `created_at`
- `started_at` — 実行開始日時
- `finished_at` — 実行完了日時
- `pid`
- `message`
- `error_type`
- `arq_job_id` — arq ジョブ ID（非同期実行時のみ）
- `option_json["traceback"]`

`message` には、設定次第で標準出力と標準エラーが入ります。

`to_dict()` に含まれるため、既存の API クライアントとの後方互換性があります。

## 同期実行の流れ

### 実行成功時

1. Task 実行前に `TaskLog` を作成する（`status=running`、`started_at` 設定）
2. 実行中の出力を `message` に蓄積する
3. 正常終了後に `status=success`、`finished_at` を設定する

### 実行失敗時

1. 実行中に例外が発生する
2. `error_type` を保存する
3. traceback を `option_json["traceback"]` に保存する
4. `status=error`、`finished_at` を設定する

## 非同期実行の流れ（arq 経由）

1. API がリクエストを受ける（`mode=async`）
2. `TaskLog` を `status=queued` で作成する
3. arq worker に job を enqueue し、`arq_job_id` を `TaskLog` に記録する
4. `TaskEnqueueResponse`（`task_log_id` + `arq_job_id`）を即座に返す
5. arq worker が job を拾い、`status=running`、`started_at` を設定する
6. 完了時に `status=success` or `status=error`、`finished_at` を設定する
7. クライアントは `GET /tasks/logs/{task_log_id}` でポーリングして完了を確認する

arq が無効な場合は自動的に同期実行にフォールバックします。

API async 実行では task ごとに Arq job metadata を指定できます。

```python
from fast_domain.invoke import task


@task(
    track=True,
    api_enabled=True,
    arq_job={"timeout": 900, "max_tries": 1},
)
def long_running_task(c):
    ...
```

## Resource locks

Declare exclusive external resources with `resource`. A resource-declared task
is tracked even when `track=False` or global API tracking is disabled, so the
same lock applies to CLI, synchronous API, and ARQ execution.

```python
from fast_domain.invoke import task


@task(resource="browser-profile")
def login(c):
    ...


@task(resource=["browser-profile", "remote-runtime"])
def crawl(c):
    ...
```

The second active task requesting any matching key is rejected with
`TaskResourceBusyError` (and API callers receive HTTP 409). Resource locks use
the TaskLog lifecycle; completed, failed, and stale process or ARQ logs no
longer hold a resource.

## Async task cancellation

When an ARQ timeout or abort cancels an invoke job, fast-domain first requests
task subprocess cancellation. On platforms that support cancellation signals,
`async def` task body receives `asyncio.CancelledError`; use `try`/`finally` to
close browsers, release locks, and flush state before it exits. The TaskLog
terminal state remains the normal cancellation error state.

Synchronous task bodies cannot receive cooperative asyncio cancellation. Their
subprocess is terminated on a best-effort basis, so they must not rely on
`finally` cleanup running after an ARQ timeout or abort.

`arq_job` 未指定時は Arq の既定 timeout / retry に依存します。
長時間 task では `timeout` を明示してください。

## 非同期実行の timeout と TaskLog

invoke task bridge は同期 task を `asyncio.to_thread()` で実行します。
Arq timeout や cancellation は await 側の失敗判定であり、同期関数本体を強制停止できるとは限りません。

このため、timeout 後に別スレッド側の task が遅れて完了する可能性があります。
TaskLog は一度 `success` または `error` の終端状態になった後、後続の runner によって別の終端状態へ戻されないよう保護されます。

長時間 task は次の前提で設計してください。

- 小さい batch に分割する
- 同じ入力を再実行しても壊れないようにする
- timeout を task ごとに明示する
- 途中までの進捗がログや DB 状態から追えるようにする

## 重複実行チェック

`config.tasks.check_duplicate = True` の場合、同じ task の直近ログを見て重複実行を防ぎます。

- 直近ログの `status` が `queued` または `running`
- 同期実行: 対象プロセスが本当に生存しているか確認する
- 非同期実行（`arq_job_id` 付き）: arq に委任済みのため、プロセス確認なしで重複として扱う

この条件なら `TaskAlreadyRunningError` を発生させます。
API 経由では `409 Conflict` として返されます。

## psutil がない場合

`psutil` が使えない環境では `block_without_psutil` が効きます。

- `True`
  - 安全側に倒して実行を止める
- `False`
  - warning を出して続行する

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    config.tasks.block_without_psutil = False
    return config
```

## Periodic stale TaskLog reconciliation

Enable `config.tasks.enable_stale_task_reconciliation` to run the built-in
`tasks.reconcile-stale-task-logs` cron task every five minutes. It reconciles
active TaskLogs even when no task-status API request arrives. For a task with a
declared ARQ timeout, a running log older than that timeout plus
`config.tasks.stale_task_timeout_grace_seconds` is finalized before process
probing, which also covers hosts without `psutil` and scheduled logs without an
ARQ job id.

Finalization sets one of three `error_type` values, defined in
`fast_domain.invoke.stale_detection`:

- `mark_stale_arq_log` -> `STALE_ARQ_JOB_ERROR_TYPE` (`"StaleArqJob"`)
- `mark_stale_process_log` -> `STALE_TASK_PROCESS_ERROR_TYPE` (`"StaleTaskProcess"`)
- `mark_stale_timeout_log` -> `STALE_TASK_TIMEOUT_ERROR_TYPE` (`"StaleTaskTimeout"`)

`STALE_ERROR_TYPES` (a `frozenset[str]` of all three) and `is_stale_error_type(error_type)`
are importable so other consumers can recognize a stale-finalized TaskLog without
hardcoding one of the three strings. The task log triage payload (see the
[Invoke Guide](./README.md#task-log-triage)) uses these to raise a
`stale_finalization` warning for every stale error type present.

## message 保存設定

`config.tasks.enable_message_logging` で stdout/stderr を `TaskLog.message` に保存するかを切り替えます。

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    config.tasks.enable_message_logging = True
    return config
```

## CLI 実行例

```bash
uv run invoke --list
uv run invoke backup
```

## TaskStatus

`TaskStatus` は `str, Enum` として定義されており、OpenAPI スキーマに列挙値として公開されます。

```python
from fast_domain.invoke import TaskStatus
```

| 値 | 意味 |
|---|---|
| `queued` | arq worker への enqueue 完了、実行待ち |
| `running` | 実行中 |
| `success` | 正常完了 |
| `error` | エラー終了 |

## 注意点

- API から実行可能なのは `api_enabled=True` のタスクのみです
- `track=False` のタスクは CLI 実行では TaskLog を作成しません
- API 実行では `config.tasks.enable_tracking=True` であれば、`track` の値に関わらず TaskLog を作成します
- API から TaskLog を参照する方法は [API ガイド](./api.md) を参照してください

## 関連ガイド

- [Invoke 概要ガイド](./README.md)
- [API ガイド](./api.md)
- [設定ガイド](./configuration.md)
