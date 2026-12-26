# Invoke API ガイド

このガイドでは、invoke task の HTTP API 公開と実行の前提、仕様、運用を説明します。

## 前提設定

API を使うには、少なくとも次の設定が必要です。

```python
def hook_config(config):
    config.auth.enable = True
    config.tasks.enable = True
    config.tasks.task_packages = "myapp.tasks"
    return config
```

- `/tasks` 配下の全 route は admin ロールのユーザーだけが呼び出せます
  (`get_current_user_with_role("admin")`)。未認証は `401`、admin 以外のユーザーは
  `403` を返します。
- `config.tasks.enable = True` で `config.auth.enable = False` の場合、`create_app()` は
  `RuntimeError` を送出して起動に失敗します。JWT secret や認証 transport の設定は
  [auth ガイド](../auth/README.md) を参照してください。
- `config.tasks.task_packages` の package は loader の許可 prefix に合う必要があります
  ([ローダーガイド](./loader.md#許可される-package-prefix) 参照)。

以降の curl 例は既定の port `8110` (`config.server_port`) と、`POST /auth/login` で得た
admin の `access_token` を `TOKEN` に設定した Bearer 認証を使います。

API 一覧と API 実行の対象になるのは `@task(api_enabled=True)` の task だけです。

```python
from fast_domain.invoke import task


@task(track=True, api_enabled=True)
def backup(c, destination="/tmp/backup"):
    """バックアップを実行する"""
    c.run(f"echo backup to {destination}")


@task(track=True)
def internal_maintenance(c):
    """内部メンテナンス"""
    c.run("echo internal")
```

この例では:

- `backup` は API 一覧に表示され、API 実行できる
- `internal_maintenance` は API には表示されず、CLI 専用

## エンドポイント一覧

### `GET /tasks`

API 公開対象 task の一覧を返します。

返却対象:

- `api_enabled=True` の task のみ

レスポンス例:

```json
[
  {
    "name": "backup",
    "doc": "バックアップを実行する",
    "track": true,
    "api_enabled": true,
    "is_running": false,
    "parameters": [
      {
        "api_name": "destination",
        "cli_names": ["destination", "d"],
        "kind": "str",
        "required": false,
        "default": "/tmp/backup",
        "help": null,
        "positional": false,
        "value_optional": false,
        "iterable": false,
        "incrementable": false
      }
    ],
    "arq_cron": null,
    "arq_random": null,
    "expected_outcome": null
  }
]
```

`doc` は task の説明です。task 関数に docstring があれば、その docstring が入ります。
docstring が無く、`@task(help={...})` で引数ごとの説明を指定している場合は、`help` の key と説明を
`key: 説明` の形の行にして、改行でつないだ文字列が入ります。どちらも無ければ `null` です。
`@task(help="...")` のように `help` に文字列を指定した task では、docstring があっても、
その文字列が入ります。ただし、`help` に文字列を指定した task が task package に 1 つでもあると、
invoke CLI は、invoke の既定の設定では、task の実行でも `invoke --list` でも `AttributeError` で失敗します。
CLI も使う project では、task の説明を docstring に書いてください。

`include_running` クエリパラメータ (既定 `true`) を `false` にすると、TaskLog とプロセス
probe による実行中判定を省略します。この場合 `is_running` は常に `false` です。
一覧だけが必要な poller や UI は `?include_running=false` を指定できます。

`arq_cron` / `arq_random` / `expected_outcome` は task に宣言した metadata をそのまま返し、
未宣言なら `null` です。`expected_outcome` の各 key は
[Task health](#get-taskshealth) を参照してください。

#### Task parameter metadata

`GET /tasks` includes a read-only `parameters` list for each API-enabled task.
Tasks without public task parameters return `parameters: []`.

Example (`update_profile(c, display_name=None)` を
`@task(api_enabled=True, help={"display_name": "Optional display name"})` で定義した task):

```json
{
  "name": "update-profile",
  "parameters": [
    {
      "api_name": "display_name",
      "cli_names": ["display-name", "d"],
      "kind": "str",
      "required": false,
      "default": null,
      "help": "Optional display name",
      "positional": false,
      "value_optional": false,
      "iterable": false,
      "incrementable": false
    }
  ]
}
```

Each item describes the current invoke task signature for display and request
construction:

- `api_name`: JSON key to send inside `TaskExecutionRequest.parameters`.
- `cli_names`: invoke CLI names such as `display-name` and generated short
  flags. These are display-only for HTTP clients.
- `kind`: coarse display type such as `str`, `bool`, `int`, `float`, or `list`.
- `required`: true only when the task function parameter has no default.
- `default`: JSON-safe default value when representable; otherwise `null`.
- `help`: per-parameter help text when declared on the invoke task.
- `positional`: whether invoke treats the parameter as positional for CLI.
- `value_optional`: whether invoke treats the flag value as optional.
- `iterable`: whether invoke treats the value as list-like.
- `incrementable`: whether invoke treats the flag as incrementable.

Use `api_name` for API execution. For example, an invoke CLI flag named
`display-name` is sent as `{"parameters": {"display_name": "Admin"}}` when the
Python function parameter is `display_name`.

For `POST /tasks/{task_name}/run`, `parameters` must be a JSON object keyed by
these `api_name` values. Unknown parameter names are rejected with HTTP 422.
A value whose JSON type does not match the parameter `kind` (`null` is always
accepted), and a JSON object value (including one nested inside a list), are
also rejected with HTTP 422, as is a string, or a list item, longer than
`config.tasks.max_parameter_string_chars`
([configuration](./configuration.md#max_parameter_string_chars)). Accepted values
are passed to the invoke task without type coercion.

This metadata is not a full validation schema. Required parameter enforcement,
richer conversion, choices, formats, and UI-specific hints are outside this
contract.

#### Scheduled parameter metadata

If an API-enabled task declares `arq_cron.parameters` or
`arq_random.parameters`, `GET /tasks` exposes that object unchanged inside the
corresponding schedule metadata. Scheduled parameter values are public task
metadata and should not contain secrets.

The scheduled parameter keys use the same `api_name` values as
`TaskExecutionRequest.parameters`. Unknown keys or values with the wrong kind
cause that scheduled task to be skipped during worker registration; other tasks
continue to register.

### `POST /tasks/{task_name}/run`

指定した task を API 経由で実行します。

#### 実行モード

`mode` クエリパラメータで実行モードを選択します。

| mode | 動作 | arq 未有効時 |
|---|---|---|
| `async`（デフォルト） | arq worker に enqueue し即座に返す | sync にフォールバック |
| `sync` | 完了まで待ってから返す | そのまま同期実行 |

#### リクエスト例

```bash
# 非同期実行（デフォルト）
curl -X POST http://localhost:8110/tasks/backup/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"parameters": {"destination": "/var/backups"}}'

# 同期実行
curl -X POST "http://localhost:8110/tasks/backup/run?mode=sync" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"parameters": {"destination": "/var/backups"}}'
```

```json
{
  "parameters": {
    "destination": "/var/backups"
  }
}
```

`parameters` is optional. When present, it must be a JSON object whose keys are
the `api_name` values returned by `GET /tasks`. Unknown keys, values of the wrong
kind, JSON object values, and strings longer than
`config.tasks.max_parameter_string_chars` return HTTP 422.

#### 非同期モードのレスポンス例

`mode=async` の場合、`TaskEnqueueResponse` を返します。

```json
{
  "status": "queued",
  "task_log_id": 456,
  "arq_job_id": "abc-123-def"
}
```

クライアントは `task_log_id` を使って `GET /tasks/logs/{log_id}` でポーリングし、
`status` が `success` または `error` になるまで待ちます。

API async 実行で長時間かかる task は、task 定義側で Arq job metadata を指定できます。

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

`arq_job` 未指定時は Arq の既定 timeout / retry に依存します。
task 本体は subprocess で実行され、Arq の timeout や cancellation では、まず subprocess に
cancellation を要請し、猶予後も終了しなければ process group ごと kill します
(詳細は [TaskLog / Tracking ガイド](./tracked_task.md#async-task-cancellation) を参照)。
長時間 task は小さい batch に分割し、冪等に再実行できるようにしてください。

#### 同期モードのレスポンス例

`mode=sync` の場合、`TaskExecutionResponse` を返します。

```json
{
  "status": "success",
  "stdout": "backup to /var/backups\n",
  "stderr": "",
  "error_type": "",
  "error_message": "",
  "task_log_id": 123
}
```

#### `TaskStatus` 列挙値

`status` フィールドは `TaskStatus` enum で、OpenAPI スキーマにも列挙値として公開されます。

| 値 | 意味 |
|---|---|
| `queued` | arq worker への enqueue 完了、実行待ち |
| `running` | 実行中 |
| `success` | 正常完了 |
| `error` | エラー終了 |

### `GET /tasks/logs`

TaskLog 一覧を返します。

主な用途:

- どの task が実行されたかを確認する
- 実行中 task を確認する
- 非同期タスクの完了状態をポーリングする
- エラーになった task を確認する

利用例:

```bash
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/logs"
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/logs?task_name=backup"
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/logs?status=running"
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/logs?error_only=true"
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/logs?order_by=id:desc"
```

フィルタ用のクエリパラメータ (`TaskLogFilterParams`):

| パラメータ | 内容 |
|---|---|
| `task_name` | task 名の部分一致 |
| `status` | `queued` / `running` / `success` / `error` |
| `error_only` | `true` でエラーのある log だけを返す |
| `created_at_from` | `created_at` がこの日時以上の log |
| `created_at_to` | `created_at` がこの日時より前の log |
| `exclude_task_names` | 除外する task 名 (繰り返し指定できる) |
| `exclude_task_name_patterns` | task 名全体に対する wildcard で除外 (`*` は 0 文字以上) |

`error_type` でのフィルタはありません。エラー種別は各 log の `error_type` フィールドを
参照してください。ページングは `offset` / `limit`、並び順は `order_by` で指定します。

`include_count` (既定 `true`) を `false` にすると総件数の count query を省略し、
`total` は `null` になります (`items` は変わりません)。`task_log_id` で状態だけを
ポーリングする client は `include_count=false` を指定できます。

### `GET /tasks/logs/{log_id}`

TaskLog 詳細を返します。

```bash
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/logs/123"
```

### `GET /tasks/health`

`@task(api_enabled=True)` の task と、`track=True` かつ `arq_cron` または `arq_random` を設定した
task ごとに、直近の TaskLog を集計した health rollup を返します。各 item の `api_enabled` で
API 経由の実行可否を判別できます。レスポンスは `{"total": N, "items": [...]}` です。

| クエリ | 既定 | 内容 |
|---|---|---|
| `task_name` | なし | task 名の部分一致 |
| `only_anomalies` | `false` | `has_anomaly=true` の task だけを返す |
| `window_hours` | `24` | 直近 N 時間の log だけを集計する。`0` で時間の cutoff なし |
| `window_count` | `50` | task ごとに集計する直近 log の最大件数 (1 以上 500 以下) |

```bash
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8110/tasks/health?only_anomalies=true"
```

各 item は `name`、`doc`、`short_description`、`api_enabled`、`runs` / `successes` / `errors` /
`error_rate`、最新 run の `last_status` / `last_run_at` / `last_duration_sec` / `last_log_id`、
`last_error_type`、`avg_duration_sec` / `max_duration_sec`、`timeout_budget_sec` / `near_timeout`、
`has_anomaly`、セミコロン区切りの `reason`、最初に確認する log の `worst_log_id` を持ちます。
task に宣言した `arq_cron` / `arq_random` / `expected_outcome` もそのまま含まれます。

- `name`: task 名
- `doc`: task の説明。[`GET /tasks`](#get-tasks) の `doc` と同じ規則で決まる
- `short_description`: `doc` の最初の 1 行。160 文字を超える場合は、先頭の 157 文字に `...` を付けた
  文字列になる。`doc` が無い場合は `null`
- `last_error_type`: 集計した log のうち、`error_type` を持つ最も新しい log の `error_type`。
  下で説明するキャンセル marker 付きの log も対象になる。該当する log が無い場合は `null`

キャンセル marker (`option_json.cancellation`) 付きの log は、`errors` の集計と
`last_status` / `error_rate` の anomaly 判定から除外されます。worker のシャットダウン等による
キャンセルを本物の失敗と区別するためです。

registry が未初期化のとき、この route は 503 を返さずにその場で registry を build します。

#### `expected_outcome`

`@task(expected_outcome={...})` に宣言した dict で、health の anomaly 判定に使う期待値です。
宣言しない場合は、直近の失敗、error rate、timeout への近さだけを判定します。

| key | 内容 |
|---|---|
| `max_duration_sec` | 最大 duration がこの秒数を超えたら anomaly。timeout budget の候補にもなる |
| `max_error_rate` | error rate がこの値 (0 以上) を超えたら anomaly |
| `near_timeout_ratio` | timeout budget に対する比率。この比率以上の duration の log で `near_timeout` (既定 `0.9`、1 を超える値は無視)。timeout 系の `error_type` の log も `near_timeout` になる |
| `flag_result_anomaly` | `true` で、task result の `has_anomaly` が真の log を `result_has_anomaly` として anomaly にする |
| `no_mismatches` | `true` で、task result の `mismatches` が 0 より大きい log を anomaly にする |
| `expects_processed_gt_zero` | `true` で、task result の `processed` が最新 run から連続して 0 の場合に anomaly にする |
| `expects_created_gt_zero` | `true` で、task result の `created` が最新 run から連続して 0 の場合に anomaly にする |
| `consecutive_zero_runs` | 上の 2 つが anomaly になる連続 run 数 (既定 `1`) |

task result は `TaskSummary.to_dict()` などで返す dict で、`TaskLog.option_json["result"]` に
保存されたものを読みます ([Task Result Diagnostics](./README.md#task-result-diagnostics)
参照)。`near_timeout` の timeout budget は `arq_job` / `arq_cron` の `timeout`、なければ
`expected_outcome.max_duration_sec` から決まります。

Python からは `fast_domain.invoke.health.get_task_health_payload(...)` で同じ payload を
取得できます (引数は上のクエリと同名)。

## エラー仕様

### 共通 (`/tasks` 配下の全 route)

- `401`
  - 未認証
- `403`
  - 認証済みだが admin ロールではない

### `GET /tasks`

- `503`
  - task registry が未初期化

### `POST /tasks/{task_name}/run`

- `404`
  - task が存在しない
- `403`
  - task は存在するが `api_enabled=False` (admin ロール不足の `403` とは別)
- `409`
  - 同じ task が既に実行中（`check_duplicate=True` の場合）
- `422`
  - `parameters` が不正 (未知の key、`kind` に合わない型の値、JSON object の値、
    `config.tasks.max_parameter_string_chars` を超える長さの文字列)
- `429`
  - 同期実行の同時実行数が `config.tasks.sync_max_concurrency` を超えた
    (arq 無効時の `mode=async` fallback を含む)
- `503`
  - task registry が未初期化
- `504`
  - 同期実行が `config.tasks.sync_timeout_seconds` を超えた
    (arq 無効時の `mode=async` fallback を含む)
- `500`
  - 実行中に予期しない例外が発生

### `GET /tasks/logs/{log_id}`

- `404`
  - 指定した log が存在しない

## `api_enabled` と `track` の関係

- `api_enabled`
  - API から見えるか、API 実行できるかを決める
- `track`
  - CLI 実行時に TaskLog 記録対象にするかどうかを決める

### 実行時の挙動

| track 設定 | CLI 実行 | API `mode=async` | API `mode=sync` |
|---|---|---|---|
| `track=False` | TaskLog 記録なし | TaskLog 記録あり | `enable_tracking=True` なら記録あり |
| `track=True` | `enable_tracking=True` なら記録あり | TaskLog 記録あり | `enable_tracking=True` なら記録あり |

> **補足**: `mode=async` では enqueue 時に必ず TaskLog を作成し、worker は TaskLog id を受け取った
> 実行を常に記録します。`enable_tracking=False` でも抑止されません。
> `mode=sync` (arq 無効時の `mode=async` fallback を含む) は、`track` の設定に関わらず
> `enable_tracking=True`（デフォルト）であれば TaskLog を記録し、`enable_tracking=False` なら記録しません。
> これは外部公開エンドポイントの監査・セキュリティ要件によるものです。
> `resource=` を宣言した task は、どの経路でも TaskLog を記録します。
>
> CLI 実行で `track=True` の task が記録されるのは、`enable_tracking=True` で invoke CLI が
> `TrackedExecutor` を使う場合だけです。`resource=` を宣言した task は tracking 設定に関わらず記録されます。
> ([CLI 実行との違い](#cli-実行との違い) 参照)。

## API 実行と registry の挙動

API は task package を毎回再探索せず、startup 時に build した task registry を参照します。

- `GET /tasks` は cached metadata を返す
- `POST /tasks/{task_name}/run` は cached task lookup を使う
- startup に失敗して registry が無い場合は `503` を返す

### registry の更新

registry は API server の process ごとの module global です。task 定義を変更しても稼働中の
API server には反映されません。反映するには **API server を再起動** して、startup 時の
registry build をやり直します。この方針は開発環境と本番環境で共通です。

```bash
uv run invoke tasks.refresh-registry
```

この task は別の CLI process で registry を build し直し、task 数
(`tasks=` / `api_enabled=`) を表示するだけです。稼働中の API server の registry は更新されません。
task package が import でき、期待した task が API 公開対象として解決されるかの確認に使えます。

## CLI 実行との違い

### CLI 実行

- `tasks.py` で `load_tasks_from_config()` が task collection を構築する
- invoke CLI は `tasks.py` の `namespace` だけを使い、自前の `Program` を作る。
  `load_tasks_from_config()` が返す `Program` の `TrackedExecutor` は使われない
- `TaskLog` を記録するには、`invoke.yaml` に `TrackedExecutor` を指定する必要がある
  (下の例)
- `async def` で宣言した task 本体を実行する場合も、同じ指定が必要になる。指定しないと、
  task 本体は実行されないまま、`invoke` コマンドが終了コード 0 で終了する
  ([Invoke タスク機能ガイド](./README.md#cli-実行の-tasklog-記録) 参照)
- `config.tasks.enable_tracking=True` なら `track=True` の task は `TaskLog` に記録される
- `config.tasks.enable_tracking=False` なら `track=True` の task は記録されない。`resource=` を宣言した task は lock のため記録される

```yaml
# invoke.yaml (project root)
tasks:
  executor_class: fast_domain.invoke.executor.TrackedExecutor
```

### API 実行

- startup 時に build 済みの registry を使う
- `api_enabled=True` の task だけが API 実行対象
- `mode=async` は常に、`mode=sync` は `enable_tracking=True` の場合に、`track` の値に関わらず `TaskLog` を記録する
- duplicate check や message logging などの実行時制御も API 実行で適用される

## 関連ガイド

- [Invoke タスク機能ガイド](./README.md)
- [TaskLog / Tracking ガイド](./tracked_task.md)
- [設定ガイド](./configuration.md)

## Async Mode Without Arq

When `mode=async` is requested while arq is disabled, the API intentionally
falls back to synchronous execution. In that case `POST /tasks/{task_name}/run`
returns the sync `TaskExecutionResponse` shape (`stdout`, `stderr`,
`error_type`, `error_message`, `task_log_id`) instead of the async
`TaskEnqueueResponse` shape (`task_log_id`, `arq_job_id`, `status`).

Sync execution and this fallback run the task body in a subprocess so API sync
mode has the same process isolation as arq-backed execution. The API awaits the
subprocess asynchronously, so the event loop can continue serving other requests
while the task is running.
