# Invoke タスク機能ガイド

fast-domain は [invoke](https://www.pyinvoke.org/) を使ってタスクを定義し、CLI 実行、TaskLog 記録、HTTP API 公開を提供します。

## できること

1. Python 関数を invoke task として登録する
2. `@task(track=True)` の task を TaskLog に記録する
3. `@task(api_enabled=True)` の task を `/tasks` API から公開する
4. arq worker 経由の非同期タスク実行とポーリングベースの状態確認をサポートする

## 基本フロー

1. `fast_domain.invoke.task` で task を定義する
2. `config.tasks.task_packages` または feature declaration で task package を解決する
3. CLI では `load_tasks_from_config()` で `Collection` を構築する
4. API では startup 時に task registry を build し、`/tasks` と `/tasks/{task_name}/run` から参照する

## タスク定義例

```python
import shlex

from fast_domain.invoke import task


@task
def info(c):
    """設定情報を表示する"""
    print("system info")


@task(track=True, api_enabled=True)
def backup(c, destination="/tmp/backup"):
    """バックアップを実行する"""
    c.run(f"echo backup to {shlex.quote(destination)}")
```

Task bodies can also be declared with `async def`. Synchronous API execution
and ARQ worker execution run a coroutine task body to completion. CLI execution
does so only when the invoke CLI uses `TrackedExecutor`, which is selected by
the `tasks.executor_class` line in `invoke.yaml`
(see [the `invoke.yaml` setting](#cli-実行の-tasklog-記録)). Without that line
the CLI does not run the task body: invoke's default executor calls the task
without awaiting the coroutine, the command still exits with status 0, and
Python reports `RuntimeWarning: coroutine '...' was never awaited`. Exceptions
raised by a coroutine task body continue through the normal TaskLog error
handling.

```python
@task(track=True, api_enabled=True)
async def refresh(c):
    await refresh_remote_data()
```

API-enabled task bodies must treat parameter values as untrusted input.
Do not interpolate parameter values directly into shell command strings. Prefer
APIs that pass argument lists; when a shell string is unavoidable, quote each
parameter value with `shlex.quote` before interpolation.

## API エンドポイント一覧

`config.tasks.enable = True` の場合、invoke API が有効になります。

前提: `/tasks` 配下の全 route は admin ロールのユーザーが必要です（未認証は `401`、
admin 以外は `403`）。`config.tasks.enable = True` で `config.auth.enable = False` の場合、
`create_app()` は `RuntimeError` で起動に失敗するため、`config.auth.enable = True` も設定します。
curl 例と設定の最小構成は [API ガイド](./api.md#前提設定) を参照してください。

- `GET /tasks`
  - `@task(api_enabled=True)` の task 一覧を返す
  - task UIs may display `parameters`, but should not treat `kind` as a
    complete validation schema
  - `?include_running=false` で TaskLog とプロセス probe による実行中判定を省略する
    （`is_running` は常に `false`）
- `GET /tasks/health`
  - `api_enabled=True` の task と、`track=True` かつ `arq_cron` または `arq_random` を
    設定した task ごとの health rollup を返す
    （[Task Health](#task-health) 参照）
- `POST /tasks/{task_name}/run?mode=async|sync`
  - 指定 task を API 経由で実行する（デフォルト: async）
  - `mode=async`: arq worker に enqueue し、`TaskEnqueueResponse` を返す
  - `mode=sync`: 同期実行し、完了まで待つ

Synchronous execution runs in an isolated child process and is bounded by
`config.tasks.sync_timeout_seconds` and
`config.tasks.sync_max_concurrency`. A timeout returns HTTP 504, and an
exhausted concurrency quota returns HTTP 429 before another child is started.
Use queued `mode=async` execution for long-running tasks.
When arq is unavailable, `mode=async` requests fall back to this synchronous
path, so the same timeout and concurrency quota apply and may return HTTP 504 or
HTTP 429.

After cancellation, subprocess reap and output-reader cleanup each wait at most
`CANCELLATION_GRACE_PERIOD_SECONDS`. If either wait expires, the parent closes
its pipe ends, records `option_json.cancellation.orphaned_descendant`, and logs
the task name and PID. The request still releases its synchronous concurrency
slot. Duplicate-run checks compare a recorded PID creation time when available;
older TaskLogs without that identity keep the existing PID check.

Captured stdout and stderr are retained independently up to
`config.tasks.max_stored_message_chars`. When output is truncated, the retained
head and tail use the existing `...[message truncated]...` marker and
`TaskLog.option_json.output_truncation` records which stream was truncated.
The [invoke capture memory benchmark](../../benchmarks/invoke_capture_memory.md)
records the retained memory difference for large outputs.
- `GET /tasks/logs`
  - TaskLog 一覧を返す
  - `?include_count=false` で総件数の count query を省略する（`total` は `null`）
- `GET /tasks/logs/{log_id}`
  - TaskLog 詳細を返す

The `exclude_task_names` and `exclude_task_name_patterns` filters accept at
most 100 values, each limited to 256 characters. A wildcard pattern may
contain at most eight `*` characters. The same bounds apply to the built-in
MCP `list_task_logs` tool.

詳細は [API ガイド](./api.md) を参照してください。

## CLI 実行

```python
# tasks.py
from fast_domain.invoke.loader import load_tasks_from_config

ns = load_tasks_from_config()
```

`load_tasks_from_config` は `fast_domain.invoke` から re-export されません。
`fast_domain.invoke.loader` から import します。

```bash
uv run invoke --list
uv run invoke backup --destination=/var/backups
```

### CLI 実行の TaskLog 記録

`load_tasks_from_config()` は `config.tasks.enable_tracking` の値に関係なく `Collection` を返し、
executor は選びません。invoke CLI が使う executor は `invoke.yaml` の `tasks.executor_class` で決まり、
指定がなければ invoke 標準の executor になります。
CLI 実行を `TaskLog` に記録するには、project root の `invoke.yaml` に次を設定します
（fast-domain 自身の repo は設定済みです。下流 project でも必要です）。

```yaml
# invoke.yaml
tasks:
  executor_class: fast_domain.invoke.executor.TrackedExecutor
```

この設定は、`async def` で宣言した task 本体を CLI で実行するためにも必要です。
設定しない場合、invoke 標準の executor は coroutine を await しないため、task 本体は実行されません。
このとき `invoke` コマンドは終了コード 0 で終了し、Python が
`RuntimeWarning: coroutine '...' was never awaited` を出します。

詳細は [TaskLog / Tracking ガイド](./tracked_task.md#cli-での-tracking-の有効化) を参照してください。

### CLI option の別名 (`argument_aliases`)

`@task(argument_aliases={...})` は、task の引数に CLI の option 名を追加します。
key には task 関数の引数名を、value には追加する option 名の tuple を指定します。

```python
from fast_domain.invoke import task


@task(argument_aliases={"source_dir": ("from",), "target_dir": ("to",)})
def copy_reports(c, source_dir, target_dir):
    ...
```

この例では、`--source-dir` と `--target-dir` に加えて、`--from` と `--to` でも同じ引数を指定できます。

```bash
uv run invoke copy-reports --from ./in --to ./out
```

- 追加した名前に `_` がある場合、CLI の option 名では、引数名と同じように `_` が `-` に変換されます。
  たとえば `("other_name",)` と書くと、option は `--other-name` になります。
- 追加されるのは CLI の option 名だけです。API 実行の `parameters` の key は引数名 (`api_name`) の
  ままです。`GET /tasks` の `cli_names` には、追加した名前が書いたとおりに (`other_name` のまま)
  入ります。
- `argument_aliases` に書いていない引数の option 名は変わりません。

## Operator Tasks

fast-domain exposes common operator workflows as root-level invoke tasks:

```bash
uv run invoke server
uv run invoke create-admin --email admin@example.com
uv run invoke user-passwd --email user@example.com
```

- `server` launches `fast_domain.run.main` and prepares `PYTHONPATH` for uvicorn
  reload children so `src.*` project imports remain resolvable.
- `create-admin` delegates to `fast_domain.auth.scripts.create_admin.main`.
  Omit `--email` or `--password` to use the interactive prompts.
- `user-passwd` delegates to `fast_domain.auth.scripts.user_passwd.main` and
  prompts for the new password. Invoked directly, the script also accepts
  `--tenant`; omitted, the account is looked up in `config.auth.tenant`.

Each command belongs to the task package of a feature, and `invoke` offers it
when that feature is enabled:

| Command | Task package | Offered when |
| --- | --- | --- |
| `server` | `fast_domain.invoke.tasks` | `config.tasks.enable = True` |
| `create-admin` | `fast_domain.auth.tasks` | `config.auth.enable = True` |
| `user-passwd` | `fast_domain.auth.tasks` | `config.auth.enable = True` |

A task package listed in `config.tasks.task_packages` is loaded regardless of
the feature switch.

`create-admin` is a different command from `auth.create-admin`, which creates
the admin from the `config.auth.default_admin_*` settings without prompting
(see [Default Admin User Creation](../auth/default_user_creation.md)).

## `track` と `api_enabled` の違い

### `track`

- `track=True`
  - CLI 実行時は `TrackedExecutor` 経由で `TaskLog` を記録する
    （`invoke.yaml` で `TrackedExecutor` を指定している場合。[上記](#cli-実行の-tasklog-記録) 参照）
- `track=False`
  - CLI 実行時は `TaskLog` を記録しない
- API 実行時は `track` の値に関わらず `TaskLog` を記録する
  - `mode=async` は `enable_tracking` に関わらず常に記録する
  - `mode=sync`（arq 無効時の `mode=async` fallback を含む）は
    `config.tasks.enable_tracking=True` のとき記録する

### `api_enabled`

- `api_enabled=True`
  - `GET /tasks` に表示され、`POST /tasks/{task_name}/run` から実行可能になる
- `api_enabled=False`
  - CLI 専用 task になる

### 組み合わせ

| track | api_enabled | CLI | API |
|---|---|---|---|
| False | False | 実行可 | 非公開 |
| True | False | TaskLog 記録あり（`TrackedExecutor` 指定時） | 非公開 |
| False | True | TaskLog 記録なし | TaskLog 記録あり |
| True | True | TaskLog 記録あり（`TrackedExecutor` 指定時） | TaskLog 記録あり |

## Arq スケジュール実行

invoke task は `arq_cron` または `arq_random` metadata を宣言すると、arq
worker 起動時に自動登録されます。どちらも `config.tasks.task_packages` または
feature declaration で解決された task package から収集されます。

`arq_cron` を宣言した task は `uv run invoke tasks.list-cron` で一覧できます。解決された
arq task package と、cron の時刻順に並べた task 名を表示します。

### 固定 cron 実行

`arq_cron` は arq の `cron()` 登録へそのまま渡す固定時刻の schedule です。

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 12, "minute": 6})
def cleanup(c):
    """毎日 12:06 UTC に実行する"""
    ...
```

### ランダム window 実行

`arq_random` は「window ごとに N 回、ランダムな時刻で実行する」ための
metadata です。

```python
from fast_domain.invoke import task


@task(track=True, arq_random={"runs": 5, "window": "1d"})
def crawl_feed(c):
    """1 日に 5 回、ランダムな時刻で実行する"""
    ...
```

- `runs`: window 内で実行する回数。正の整数のみ指定できます。
- `window`: planner の周期とランダム抽選範囲。`"1d"`、または `"12h"` /
  `"6h"` / `"1h"` のように 24 時間を割り切れる hour window を指定できます。
- window の開始時刻と job id の window key は UTC 固定で計算します。
- `arq_cron` と `arq_random` は同じ task に同時指定できません。同時指定した場合は
  decorator 評価時に `TypeError` になります。

内部的には、`arq_random` は window 開始時刻に動く planner cron を 1 つ登録します。
planner は window 内の random offset を `runs` 個計算し、対象 task を実行する
deferred job を `ArqRedis.enqueue_job(..., _defer_by=<seconds>)` で enqueue します。
待機中の job は Redis の arq queue に保持され、worker slot を占有しません。
TaskLog は planner 実行時ではなく、deferred job が発火して task body を実行するときに
作成されます。

運用上の注意:

- deferred job は Redis に保存されるため、Redis restart をまたいで保持するには Redis
  persistence が必要です。
- planner cron が window 開始時に動かなかった場合、その window の random job は作成されません。
- random offset は近い時刻に偏る可能性があります。同時実行に敏感な task では worker
  concurrency や task 側の排他制御を考慮してください。

今後の拡張候補:

- `active_hours`: 例 `active_hours=[9, 21]` のように抽選範囲を時間帯へ制限する。
- `min_gap`: 例 `min_gap="30m"` のように実行間隔の下限を設ける。
- ranged `runs`: 例 `runs=[3, 7]` のように実行回数自体をランダム化する。

## API の task registry

API は毎回 task package を再探索せず、startup 時に build した task registry を参照します。

- `GET /tasks` は cached metadata を返す
- `POST /tasks/{task_name}/run` は cached task lookup を使う
- registry が未初期化のままなら API は `503 Service Unavailable` を返す

### registry 更新

registry は API server の process ごとの module global です。task 定義を変更した後は
**API server を再起動** して、startup 時の registry build をやり直します。
開発環境と本番環境で挙動は分岐しません。

```bash
uv run invoke tasks.refresh-registry
```

`tasks.refresh-registry` は別の CLI process で registry を build し直して task 数を表示する
だけで、稼働中の API server の registry は更新しません（task package が解決できるかの確認に使えます）。

## Task Log Triage

`fast_domain.invoke.triage.get_task_log_triage_payload` (and the underlying
`build_task_log_triage`) is the generic owner of full-window TaskLog triage
rules. Downstream projects should treat it as the source of truth for these
checks instead of re-deriving them from `arq_cron` or `TaskLog.error_type`.

The triage functions and constants are defined in `fast_domain.invoke.triage`;
import them from there. `fast_domain.invoke.health` also resolves these names,
so imports written against that module keep working:
`get_task_log_triage_payload`, `build_task_log_triage`,
`format_task_log_triage`, `expected_cron_firings`, `cron_minute_slots`,
`min_cron_interval`, `DEFAULT_STUCK_THRESHOLD_MINUTES`,
`DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN` and `MESSAGE_HEAD_CHARS`.

Each task's triage row carries a `warnings` list of `{type, count, log_ids}`
entries (some warning types add further fields):

- `stuck_task_log`: a `queued`/`running` log older than `stuck_threshold_minutes`.
- `empty_error_diagnostics`: an `error` log with no `error_type`, message head,
  or traceback.
- `stale_finalization`: one entry per stale `error_type` present (see
  [Periodic stale TaskLog reconciliation](./tracked_task.md#periodic-stale-tasklog-reconciliation)),
  carrying `error_type` alongside `type`/`count`/`log_ids`.
- `missing_cron_runs` / `cron_success_count_mismatch`: derived from
  `arq_cron` via `expected_cron_firings`. Non-stuck `queued`/`running` logs
  count as pending successes in the success comparison. The
  `cron_success_count_mismatch` warning adds `expected`, `observed`, and signed
  `delta` (`observed - expected`; negative is short, positive is long).
- `scheduled_run_overdue`: the newest log for a task with `arq_cron` is older
  than `min_cron_interval(arq_cron)` plus `overdue_margin` (default 15
  minutes). Not raised when `arq_cron` is absent or there are no logs in the
  window.

`get_task_log_triage_payload` / `build_task_log_triage` accept an
`overdue_margin: timedelta` parameter to tune that margin.

`format_task_log_triage(payload, *, verbose=False)` renders the payload for a
terminal. It renders every warning field, including fields added by future
rules. Compact mode keeps each task row on one line; verbose mode expands row
fields onto separate lines.

Project-specific rules can be added with `config.tasks.triage_rule_hooks`, a
list of dotted callable paths. Each callable receives `(item, logs)` and must
return a list of warning dictionaries containing `type` and `count`; returned
warnings are appended after the built-in rules. Any warning makes the row's
`ok` field false. Hook paths are resolved when `create_app()` builds the
application and again before each triage run, so a missing or non-callable
target stops app startup or the triage task. They are deliberately not
resolved inside config initialization, which runs at import time.

Run the triage task from Invoke:

```bash
uv run invoke tasks.task-log-triage --window-hours 24 --stuck-threshold-minutes 60
uv run invoke tasks.task-log-triage --json
```

The task prints the rendered report by default or the JSON payload with
`--json`. It exits with status 1 when any row has a warning, so cron and CI can
gate on the result.

Triage covers `api_enabled=True` tasks plus tasks with `track=True` and an
`arq_cron` or `arq_random` schedule. Each row carries `api_enabled` so callers
can tell whether the task can be run through the API. `GET /tasks` still lists
only `api_enabled=True` tasks. Logs that carry the `option_json.cancellation`
marker (worker cancellation or timeout, see
[TaskLog / Tracking](./tracked_task.md#option_json-の主な-key)) are excluded from
the per-task `errors` count and `error_log_ids`.

### Paginated window fetch

`build_task_log_triage` needs every TaskLog in the window (not a capped
sample) to keep its per-task counts and warning checks accurate. It uses
`TaskLogRepository.find_all()` with the task-name and time-window filters;
repom walks the results in bounded pages using primary-key keyset pagination.
The page size defaults to `TaskLogRepository.max_limit`, currently `1000`.
`find_all()` returns primary-key ascending, so fast-domain reverses the combined
result once to keep the health checks' newest-first ordering.

### Public cron helpers

To reason about `arq_cron` cadence without copying private helpers, use:

- `cron_minute_slots(value, *, minimum, maximum)`: parse an `arq_cron["hour"]`
  or `arq_cron["minute"]` value into the set of configured slots (`None` when
  unparseable).
- `min_cron_interval(arq_cron) -> timedelta | None`: the minimum gap between
  configured firings, or `None` when `arq_cron` is absent or unparseable.
- `normalize_datetime(value) -> datetime`: coerce a naive `datetime` to UTC,
  leaving timezone-aware values unchanged.

`cron_minute_slots` and `min_cron_interval` are defined in
`fast_domain.invoke.triage`, and `normalize_datetime` is defined in
`fast_domain.invoke.health`. All three can be imported from
`fast_domain.invoke.health`.

`fast_domain.invoke.tasks.tasks.get_declared_task_timeouts()` is also public. It
returns `dict[task_name, dict[origin, seconds]]`, where origin is `arq_job` or
`arq_cron`; tasks without a positive declared timeout are omitted. Cron entries
use the cron timeout, falling back to the task's arq job timeout when needed.

## Remote Resource Ownership

`RemoteResourceOwnershipService.list_active(*, include_quarantined=True)` lists
held ownerships and, by default, quarantined ownerships. Each row includes
stale diagnostics for a terminal TaskLog, a missing same-host owner process,
and an age beyond the owning task's declared timeout for its execution origin.
The service rows omit recovery tokens.

Use the Invoke listing task for an operator-safe view:

```bash
uv run invoke tasks.list-remote-resources
uv run invoke tasks.list-remote-resources --json
```

The listing includes held and quarantined records and never prints recovery
tokens.

## Task Health

`GET /tasks/health` は `api_enabled=True` の task と、`track=True` かつ `arq_cron` または
`arq_random` を設定した task ごとに、直近の TaskLog（既定は 24 時間・task あたり 50 件）を
集計した rollup を返します。各 item の `api_enabled` で API 経由の実行可否を判別できます。
Python からは
`fast_domain.invoke.health.get_task_health_payload(task_name=None, only_anomalies=False,
window_hours=24.0, window_count=50)` で同じ payload を取得できます。health と
[Task Log Triage](#task-log-triage) はどちらも同じ task scope です。

`@task(expected_outcome={...})` に健全な結果の期待値を宣言すると、anomaly 判定に使われます。

```python
from fast_domain.invoke import task


@task(
    track=True,
    api_enabled=True,
    expected_outcome={
        "max_duration_sec": 600,
        "max_error_rate": 0.1,
        "expects_processed_gt_zero": True,
        "consecutive_zero_runs": 3,
    },
)
def sync_items(c):
    ...
```

使える key は `no_mismatches` / `expects_processed_gt_zero` / `expects_created_gt_zero` /
`consecutive_zero_runs` / `max_duration_sec` / `max_error_rate` / `near_timeout_ratio` /
`flag_result_anomaly` です。各 key の意味とクエリパラメータ、レスポンス field は
[API ガイド](./api.md#get-taskshealth) を参照してください。

## Item-scoped tasks

`@task(item_scoped=True)` の task は、
`fast_domain.invoke.service.enqueue_invoke_task_allowing_duplicate_task_log()` で task 名単位の
重複 TaskLog チェックを省略して enqueue できます。詳細は
[TaskLog / Tracking ガイド](./tracked_task.md#item-scoped-tasks) を参照してください。

## Agent-safe TaskLog views (importable)

`fast_domain.invoke.views` holds the presentation functions behind the
built-in `list_task_logs` / `get_task_log` MCP tools
(`fast_domain.ai.tools.task_logs`). They are plain importable functions, not
MCP-only helpers, so any transport (an invoke task, a REST route, a cron
report) can reuse the same agent-safe task-log view without going through MCP
or reimplementing it:

- `safe_task_log_view(log: TaskLog) -> dict` — text profiles and parsed
  traceback locations, no raw `message`/`option_json`.
- `raw_task_log_view(log: TaskLog) -> dict` — the raw `message`,
  `option_json`, and `traceback`, each wrapped by
  `fast_domain.agent_safe.quarantine`; treat the result as untrusted log data.
- `traceback_from_option_json(option_json) -> str` — the traceback text
  stored in a TaskLog's `option_json`, or `""`.

## Task Result Diagnostics

`fast_domain.invoke.diagnostics.TaskSummary` is the supported way to build the
structured result a tracked task returns. Its `to_dict()` output is the
contract `fast_domain.invoke.health` reads: `has_anomaly` drives the opt-in
`expected_outcome.flag_result_anomaly` health check (reported as the
`result_has_anomaly` reason in [Task Health](#task-health), not as a Task Log
Triage warning), and
`mismatches` / `processed` / `created` counts feed the other `expected_outcome`
checks when present.

```python
from fast_domain.invoke import task
from fast_domain.invoke.diagnostics import TaskSummary


@task(track=True, api_enabled=True)
def sync_items(c):
    summary = TaskSummary("sync.items")
    summary.add_count("processed", 120)
    summary.add_count("mismatches", 2, note="stale rows")
    summary.add_detail("item 42 missing checksum", anomaly=True)
    return summary.emit()
```

- `add_count(key, value, *, note=None)` records a count; `has_anomaly` flips
  to `True` when `key` is in `anomaly_count_keys` and `value` is a positive
  `int`/`float` (a `bool` value never counts as positive, even `True`).
- `anomaly_count_keys` defaults to `DEFAULT_ANOMALY_COUNT_KEYS`
  (`error`, `errors`, `failed`, `failures`, `unresolved`, `mismatches`).
  Extend it instead of replacing it: `TaskSummary("name",
  anomaly_count_keys=DEFAULT_ANOMALY_COUNT_KEYS | {"quarantined"})`.
- `add_detail(detail, *, anomaly=False)` appends a console-safe detail line
  (re-encoded through the console's actual `sys.__stdout__.encoding`, so a
  non-encodable character is replaced instead of raising
  `UnicodeEncodeError` on a Windows console) and can flip `has_anomaly`
  directly. Details beyond `detail_limit` are counted, not stored.
- `emit()` prints `format()` for CLI/log readability and returns `to_dict()`
  for the tracked task's return value.

A task can also `return summary` directly: `sanitize_task_result` (used when
persisting the task result) accepts any object with a `to_dict()` method, not
just a `dict`.

## 関連ガイド

- [API ガイド](./api.md)
- [ローダーガイド](./loader.md)
- [TaskLog / Tracking ガイド](./tracked_task.md)
- [設定ガイド](./configuration.md)
- [CLI parameter helper ガイド](./cli_helpers.md)

## Scheduled Worker Launch Mode

Worker launch mode controls both scheduling and scheduled execution.
`tasks.worker-start` enables scheduled invoke work. `tasks.worker-start-no-cron`
sets `FAST_DOMAIN_ARQ_CRON_ENABLED=0`, which omits scheduled-origin execution
functions from `WorkerSettings.functions`. A no-cron worker therefore does not
run `arq_cron` task bodies or deferred `arq_random` task bodies that were queued
before the worker started. Tasks with `api_enabled=True` remain available through
their on-demand `invoke_task:*` job names.

When `config.tasks.enable_stale_task_reconciliation = True`, the built-in
`tasks.reconcile-stale-task-logs` cron task runs every five minutes.

## Cron Parameters

`arq_cron` can include fixed task parameters:

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 3, "minute": 15, "parameters": {"limit": 100}})
def cleanup(c, limit=10):
    ...
```

`parameters` must be a JSON object keyed by the task parameter `api_name` values
exposed by `GET /tasks`. Each value must match that parameter's `kind` from
`GET /tasks`; fast-domain does not coerce JSON scalar values. For example, a
parameter with kind `str` must use a JSON string, not a JSON number or boolean.
Unknown keys or values with the wrong kind cause that scheduled task to be
skipped during worker registration; other scheduled tasks continue to register.

For API-enabled tasks, `GET /tasks` exposes `arq_cron` metadata unchanged.
Scheduled parameter values are therefore visible in task metadata; do not store
secrets in `arq_cron.parameters`.

## Cron Timeout And Retry Resolution

Scheduled `arq_cron` jobs resolve `timeout` and `max_tries` in this order:

1. `arq_cron["timeout"]` / `arq_cron["max_tries"]`
2. `arq_job["timeout"]` / `arq_job["max_tries"]`
3. Arq defaults

Use `arq_job` for the normal execution budget shared by API async and cron
runs. Set `arq_cron` values only when the scheduled run should use a different
budget.

## Random Parameters

`arq_random` can also include fixed task parameters:

```python
from fast_domain.invoke import task


@task(track=True, arq_random={"runs": 5, "window": "1d", "parameters": {"mode": "full"}})
def sync_feed(c, mode="incremental"):
    ...
```

`parameters` must be a JSON object keyed by the task parameter `api_name` values
exposed by `GET /tasks`. Each value must match that parameter's `kind` from
`GET /tasks`; fast-domain does not coerce JSON scalar values. For example, a
parameter with kind `str` must use a JSON string, not a JSON number or boolean.
Unknown keys or values with the wrong kind cause that scheduled task to be
skipped during worker registration; other scheduled tasks continue to register.

The random planner stores these values in deferred arq jobs so the eventual task
execution receives the same parameters. The stable deferred job id does not
include parameter values, so rerunning the planner for the same task/window/run
keeps the same idempotency behavior.

For API-enabled tasks, `GET /tasks` exposes `arq_random` metadata unchanged.
Scheduled parameter values are therefore visible in task metadata; do not store
secrets in `arq_random.parameters`.
