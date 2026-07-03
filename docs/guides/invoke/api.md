# Invoke API ガイド

このガイドでは、invoke task の HTTP API 公開と実行の前提、仕様、運用を説明します。

## 前提設定

API を使うには、少なくとも次の設定が必要です。

```python
def hook_config(config):
    config.tasks.enable = True
    config.tasks.task_packages = "myapp.tasks"
    return config
```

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
    "is_running": false
  }
]
```

#### Task parameter metadata

`GET /tasks` includes a read-only `parameters` list for each API-enabled task.
Tasks without public task parameters return `parameters: []`.

Example:

```json
{
  "name": "create-admin",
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
Values are passed to the invoke task without type coercion.

This metadata is not a full validation schema. Required parameter enforcement,
richer conversion, choices, formats, and UI-specific hints are outside this
contract.

#### Scheduled parameter metadata

If an API-enabled task declares `arq_cron.parameters` or
`arq_random.parameters`, `GET /tasks` exposes that object unchanged inside the
corresponding schedule metadata. Scheduled parameter values are public task
metadata and should not contain secrets.

The scheduled parameter keys use the same `api_name` values as
`TaskExecutionRequest.parameters`. Unknown keys fail worker registration.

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
curl -X POST http://localhost:8000/tasks/backup/run \
  -H "Content-Type: application/json" \
  -d '{"parameters": {"destination": "/var/backups"}}'

# 同期実行
curl -X POST "http://localhost:8000/tasks/backup/run?mode=sync" \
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
the `api_name` values returned by `GET /tasks`. Unknown keys return HTTP 422.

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
timeout は job の失敗判定であり、`asyncio.to_thread()` 上の同期 task 本体を強制停止できるとは限りません。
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
curl "http://localhost:8000/tasks/logs"
curl "http://localhost:8000/tasks/logs?task_name=backup"
curl "http://localhost:8000/tasks/logs?status=running"
curl "http://localhost:8000/tasks/logs?error_type=ValueError"
curl "http://localhost:8000/tasks/logs?order_by=id:desc"
```


### `GET /tasks/logs/{log_id}`

TaskLog 詳細を返します。

```bash
curl "http://localhost:8000/tasks/logs/123"
```

## エラー仕様

### `GET /tasks`

- `503`
  - task registry が未初期化

### `POST /tasks/{task_name}/run`

- `404`
  - task が存在しない
- `403`
  - task は存在するが `api_enabled=False`
- `409`
  - 同じ task が既に実行中（`check_duplicate=True` の場合）
- `503`
  - task registry が未初期化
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

| track 設定 | CLI 実行 | API 実行 | config.tasks.enable_tracking=False |
|---|---|---|---|
| `track=False` | TaskLog 記録なし | TaskLog 記録あり | TaskLog 記録なし |
| `track=True` | TaskLog 記録あり | TaskLog 記録あり | TaskLog 記録なし |

> **補足**: API 実行時は `track` の設定に関わらず、`enable_tracking=True`（デフォルト）であれば常に TaskLog を記録します。
> これは外部公開エンドポイントの監査・セキュリティ要件によるものです。
> CLI 実行時のみ `track=True` のタスクだけが TaskLog 記録対象になります。

## API 実行と registry の挙動

API は task package を毎回再探索せず、startup 時に build した task registry を参照します。

- `GET /tasks` は cached metadata を返す
- `POST /tasks/{task_name}/run` は cached task lookup を使う
- startup に失敗して registry が無い場合は `503` を返す

### registry refresh

task 定義を変更した後は、次の task を手動実行して registry を更新します。

```bash
uv run invoke tasks.refresh-registry
```

この方針は開発環境と本番環境で共通です。

## CLI 実行との違い

### CLI 実行

- `load_tasks_from_config()` が task collection を構築する
- `enable_tracking=True` の場合は `TrackedExecutor` を使う
- `track=True` の task は `TaskLog` に記録される

### API 実行

- startup 時に build 済みの registry を使う
- `api_enabled=True` の task だけが API 実行対象
- `enable_tracking=True` の場合は `track` の値に関わらず `TaskLog` を記録する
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
