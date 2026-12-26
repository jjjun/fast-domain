# Invoke TaskLog / Tracking ガイド

## Remote fail-closed resources

Tasks whose effects continue outside the local process can opt in with
`resource="shared-key", resource_policy="remote_fail_closed"`. This policy is
supported only on PostgreSQL. It persists a separate ownership record with a
host diagnostic field and an unguessable acquisition token; neither TaskLog
completion, retention cleanup, a missing PID, an absent ARQ job, timeout, nor
cancellation releases it after the task body claims execution. A queued API
execution that becomes terminal before claiming the task body releases its
token-fenced ownership.

Use `remote_resource_acknowledged_completion=True` only when the task body has
explicitly confirmed remote cleanup. Otherwise completion quarantines the
resource. Operators inspect it with `invoke tasks.inspect-remote-resource` and may
recover it only with `invoke tasks.recover-remote-resource`, the recorded token, an
explicit stopped-work confirmation, actor, reason, and evidence. Recovery is
audited and token-fenced, so a late prior owner cannot release a replacement.

Both operator commands print JSON. Recovery requires the boolean
`--confirmed-stopped` flag after independently verifying that remote work has
stopped; omitting it rejects recovery. For example:

```bash
uv run invoke tasks.inspect-remote-resource --resource-key browser-profile
uv run invoke tasks.recover-remote-resource --resource-key browser-profile --expected-token TOKEN --actor operator --reason "worker stopped" --evidence "remote session termination verified" --confirmed-stopped
```

Apply migration `aa2c4e6f8a0b` before enabling the policy. Drain or explicitly
stop existing queued/running legacy jobs sharing the keys, then upgrade every
worker and opt every consumer path into this policy. Existing TaskLogs are not
converted into protected claims by a code upgrade. Only then treat the resource
as fully covered. The token fences database
ownership only; it does not make remote browser effects exactly once.

Domain-owned holders can import `RemoteResourceOwnershipService` from
`fast_domain.invoke.remote_resources`. Within a database transaction call
`acquire(["shared-key"])` and commit before starting work. Retain the returned
`RemoteResourceClaim` values. Only call `release(claim)` after explicitly
acknowledging remote work and cleanup completed; commit that transaction. On
interruption retain the claim for audited `recover(...)`, which requires the
same confirmation and evidence as the operator command. Service methods share
the caller's transaction and never commit independently. Hostname and PID are
diagnostic fields; neither constitutes proof that remote work stopped.

このガイドでは、invoke タスク実行時の `TaskLog` 保存と `TrackedExecutor` の挙動を説明します。

API エンドポイントの使い方は [API ガイド](./api.md) を参照してください。

## 概要

`config.tasks.enable_tracking = True` の場合、以下の動作をします：

**CLI 実行**: invoke CLI が `TrackedExecutor` を使う場合に、`@task(track=True)` のタスクを `TaskLog` に保存する
  - `TrackedExecutor` は `invoke.yaml` の `tasks.executor_class` で指定する（[CLI での Tracking の有効化](#cli-での-tracking-の有効化) 参照）

**API 実行（同期）**: `execute_invoke_task_in_subprocess()` が subprocess で実行し、**全てのタスク** を `TaskLog` に保存する（`@task(api_enabled=True)` 対象）

**API 実行（非同期）**: `enqueue_invoke_task()` が `TaskLog` を `status=queued` で作成し、arq worker に委任する
  - 理由: 外部公開エンドポイントは監査・セキュリティのため常に記録
  - 非同期実行の `TaskLog` は `enable_tracking` に関わらず作成される

## 基本設定

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    return config
```

```python
# tasks.py
from invoke import Program
from fast_domain.invoke.loader import load_tasks_from_config

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

## CLI での Tracking の有効化

invoke CLI は `tasks.py` から `namespace` だけを読み取り、自前の `Program` を作ります。
`load_tasks_from_config()` が返す `Program` に設定された `TrackedExecutor` は CLI では使われません。
CLI 実行を `TaskLog` に記録するには、project root の `invoke.yaml` で executor を指定します。

```yaml
# invoke.yaml
tasks:
  executor_class: fast_domain.invoke.executor.TrackedExecutor
```

- fast-domain 自身の repo は `invoke.yaml` でこの設定を持つため、
  `config.tasks.enable_tracking=True` かつ `@task(track=True)` の CLI 実行が記録されます。
  下流 project でも同じ設定が必要です。無いと CLI 実行は記録されません。
- `config.tasks.enable_tracking=False` の場合、`@task(track=True)` でも CLI 実行は記録されません。
  `resource=` を宣言した task は、resource lock のため引き続き記録されます。
  CLI の通常の tracking を止めるには `config.tasks.enable_tracking = False` にしてください。
- `async def` で宣言した task 本体を CLI で実行する場合も、この設定が必要です。CLI で coroutine の
  task 本体を最後まで実行するのは `TrackedExecutor` だけで、これは `@task(track=True)` や
  `config.tasks.enable_tracking` の値に関係しません。設定が無いと、task 本体は実行されないまま
  `invoke` コマンドが終了コード 0 で終了し、Python が
  `RuntimeWarning: coroutine '...' was never awaited` を出します。
- API 実行（同期・非同期）は `invoke.yaml` に依存しません。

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
  - `config.tasks.enable_tracking=True` の場合に `TaskLog` を作成・更新する
  - `resource=` を宣言した task は tracking 設定に関わらず記録される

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
- `resource_keys` — task が宣言した resource lock key のリスト（[Resource locks](#resource-locks) 参照）
- `option_json["traceback"]`
- `has_error` — `to_dict()` / API レスポンスだけにある計算 field（DB column ではない）。
  `status=error` または `error_type` があり、かつキャンセル marker が無い場合に `true`

`message` には、設定次第で標準出力と標準エラーが入ります。

### `option_json` の主な key

- `traceback` — 失敗時の traceback
- `result` — task の戻り値（`sanitize_task_result` を通した dict）
- `output_truncation` — 切り詰めた stream（`stdout` / `stderr`）
- `cancellation` — arq job の timeout/cancel、または同期 API timeout（HTTP 504）で終了したときの marker
  `{"cancelled": true, "timed_out": <bool>}`。`timed_out` は timeout 由来かどうかを示し、
  timeout を宣言していない task にも書き込まれる
- `execution_origin` — `arq_cron` 実行の TaskLog に設定される内部識別情報
- `timeout` — timeout で終了したときの `{"timed_out": true, "timeout_seconds": ...}`
- `cancel_delivery_lag` — timeout を宣言した task が timeout 以外の cancel で終了したときの、
  cancellation 配送の遅れの記録（`late_seconds` / `threshold_seconds` / `warned` など）。
  `warned=true` は worker の event loop が詰まっていた可能性を示す

`cancellation` marker 付きの log は、`has_error` と、health / triage の error 件数
（`errors` / `error_log_ids`）から除外されます。worker のシャットダウン等による
キャンセルを本物の失敗と区別するためです。timeout 由来（`timed_out=true`）で
`error_type` が timeout 系の log は、health の `near_timeout` 判定の対象に残ります。
同期 API の timeout で HTTP 504 を返す場合も marker が付き、error 件数から除外されます。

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
is tracked even when `track=False` or global API tracking is disabled. CLI
execution uses the same lock only when `TrackedExecutor` is selected through
`invoke.yaml` `tasks.executor_class`; synchronous API and ARQ execution also use
the lock.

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
`TaskResourceBusyError` (and API callers receive HTTP 409). With the default
local resource policy, locks use the TaskLog lifecycle; completed, failed, and
stale process or ARQ logs no longer hold a resource. The opt-in
`remote_fail_closed` policy retains ownership until acknowledged remote
completion or audited operator recovery, as described above.

`TaskLog.option_json.resource_claims` contains resource keys only. The ownership
table retains the capability tokens; use `invoke tasks.inspect-remote-resource`
to read the current token needed by the audited recovery command. TaskLog API
and MCP readers also redact token values from older rows. New TaskLogs record
the process creation time beside the PID in `option_json.pid_create_time` so a
reused PID is finalized as stale; existing rows without this field retain the
previous PID liveness check.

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

API jobs use the `arq_job` timeout. Cron executions use the `arq_cron` timeout
and fall back to the `arq_job` timeout. `arq_random` executions do not take a
timeout, so they always use ARQ's effective 300-second worker default.
Registration logs a warning for each `remote_fail_closed` execution path that
uses that default; set an explicit timeout for every path that supports one.

## 非同期実行の timeout と TaskLog

invoke task bridge は task 本体を subprocess で実行します。Arq の timeout や cancellation では、
まず subprocess に cancellation を要請し、猶予後も終了しなければ process group ごと kill します
（同期 API 実行の `config.tasks.sync_timeout_seconds` も同じ hard timeout です）。
同期 task 本体は cooperative な cancellation を受け取れないため、kill 前に `finally` が
実行される保証はありません（[Async task cancellation](#async-task-cancellation) 参照）。

TaskLog は一度 `success` または `error` の終端状態になった後、後続の runner によって別の終端状態へ戻されないよう保護されます。

長時間 task は次の前提で設計してください。

- 小さい batch に分割する
- 同じ入力を再実行しても壊れないようにする
- timeout を task ごとに明示する
- 途中までの進捗がログや DB 状態から追えるようにする

## 重複実行チェック

`config.tasks.check_duplicate = True` の場合、同じ task の直近ログを見て重複実行を防ぎます。

- 直近ログの `status` が `queued` または `running`
- `arq_job_id` がある場合: Redis の arq job status を確認する。`deferred` /
  `queued` / `in_progress` は重複として扱う。`complete` / `not_found` は `StaleArqJob` として
  finalize し、再実行を許可する（判定できない status は重複として扱う）
- それ以外で `pid` があり psutil が使える場合: プロセスが生存していれば重複として扱う。プロセスが無ければ
  `StaleTaskProcess` として finalize し、再実行を許可する
- `pid` も `arq_job_id` も無い場合: psutil が無ければ `block_without_psutil` に従い、
  psutil があれば確認できないため重複として扱う

この条件なら `TaskAlreadyRunningError` を発生させます。
API 経由では `409 Conflict` として返されます。

When `arq_job_id` is present, the Redis status is authoritative regardless of
the recorded PID. A Redis lookup failure produces an unknown status, which is
treated as active; the guard does not mark the log stale and blocks a new run.

## Item-scoped tasks

`@task(item_scoped=True)` は、同じ task を対象 item ごとに並行して enqueue してよいことを
宣言します。呼び出し側は
`fast_domain.invoke.service.enqueue_invoke_task_allowing_duplicate_task_log(task_name, **kwargs)`
を使うと、`check_duplicate` による task 名単位の重複 TaskLog チェックを省略して enqueue できます。

```python
from fast_domain.invoke import task


@task(track=True, api_enabled=True, item_scoped=True)
def sync_item(c, item_id: int):
    ...
```

- `item_scoped=False`（既定）の task でこの関数を呼ぶと `ValueError` になります。
- 省略されるのは task 名単位の重複チェックだけです。`resource=` による resource lock は
  引き続き適用されます。
- `POST /tasks/{task_name}/run` は通常の `enqueue_invoke_task()` を使うため、
  `item_scoped=True` の task でも重複チェックが適用されます。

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
declared ARQ timeout, reconciliation applies the `arq_job` timeout to API async
logs with an `arq_job_id`, and the effective `arq_cron` timeout to logs marked
with `option_json["execution_origin"] == "arq_cron"` (falling back to the
`arq_job` timeout when the cron timeout is omitted). A matching ARQ log older
than its timeout plus `config.tasks.stale_task_timeout_grace_seconds` is
finalized before process probing. CLI and sync API logs do not use ARQ timeouts
and continue through PID probing.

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
