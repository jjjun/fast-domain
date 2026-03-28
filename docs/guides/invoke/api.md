# Invoke API ガイド

このガイドでは、invoke タスクを HTTP API 経由で参照・実行・確認する方法を説明します。

## 前提条件

API を使うには、少なくとも次の設定が必要です。

```python
def hook_config(config):
    config.tasks.enable = True
    config.tasks.task_packages = "myapp.tasks"
    return config
```

API 一覧や API 実行の対象になるのは `@task(api_enabled=True)` のタスクだけです。

現在の task API は admin 限定です。

期待値:

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200`

```python
from fast_domain.invoke import task


@task(track=True, api_enabled=True)
def backup(c, destination="/tmp/backup"):
    """バックアップを実行"""
    c.run(f"echo backup to {destination}")


@task(track=True)
def internal_maintenance(c):
    """内部メンテナンス"""
    c.run("echo internal")
```

この例では:

- `backup` は API 一覧に表示され、API 実行も可能
- `internal_maintenance` は API には表示されず、API 実行も不可

## エンドポイント一覧

### `GET /tasks`

API 公開対象のタスク一覧を返します。

返却対象:

- `api_enabled=True` のタスクのみ

レスポンス例:

```json
[
  {
    "name": "backup",
    "doc": "バックアップを実行",
    "track": true,
    "api_enabled": true
  }
]
```

### `POST /tasks/{task_name}/run`

指定したタスクを API 経由で実行します。

リクエスト例:

```bash
curl -X POST http://localhost:8000/tasks/backup/run \
  -H "Content-Type: application/json" \
  -d '{"parameters": {"destination": "/var/backups"}}'
```

リクエストボディ:

```json
{
  "parameters": {
    "destination": "/var/backups"
  }
}
```

レスポンス例:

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

主なレスポンス項目:

- `status`
- `stdout`
- `stderr`
- `error_type`
- `error_message`
- `task_log_id`

### `GET /tasks/logs`

TaskLog 一覧を返します。

主な用途:

- どのタスクが実行されたかを確認する
- 実行中タスクを確認する
- エラーになったタスクを確認する

利用例:

```bash
curl "http://localhost:8000/tasks/logs"
curl "http://localhost:8000/tasks/logs?task_name=backup"
curl "http://localhost:8000/tasks/logs?is_running=true"
curl "http://localhost:8000/tasks/logs?error_type=ValueError"
curl "http://localhost:8000/tasks/logs?order_by=id:desc"
```

### `GET /tasks/logs/{log_id}`

TaskLog の詳細を返します。

```bash
curl "http://localhost:8000/tasks/logs/123"
```

## エラー仕様

### `POST /tasks/{task_name}/run`

- `404`
  - タスクが存在しない
- `403`
  - タスクは存在するが `api_enabled=False`
- `500`
  - 実行中に例外が発生した

### `GET /tasks/logs/{log_id}`

- `404`
  - 指定した log が存在しない

## `api_enabled` と `track` の関係

- `api_enabled`
  - **API から見えるか、API 実行できるか（デフォルト: False）**
  - `True` のタスクのみ `GET /tasks` に表示され、`POST /tasks/{task_name}/run` で実行可能
  
- `track`
  - **CLI 実行時にタスク実行ログを記録するか（デフォルト: False）**
  - API 実行時の動作は異なる（詳細は下表参照）

### 実行方式による `track` の扱い

| track 属性 | CLI 実行 | API 実行 | config.tasks.enable_tracking=False |
|---|---|---|---|
| `track=False` | 記録なし | **記録される** | 記録なし |
| `track=True` | 記録される | 記録される | 記録なし |

#### 重要な設計原則

**API 実行は外部公開エンドポイントであるため、セキュリティ・監査・重複チェックの観点から以下を保証します：**

1. **API 実行は `track` 属性に関わらず常に記録される**（`enable_tracking=True` の場合）
2. `config.tasks.enable_tracking=False` が設定された場合のみ、API 実行でも記録されない
3. 重複実行チェック（`check_duplicate`）も API 実行で常に適用

#### 設定値の効果

| 設定 | CLI | API |
|---|---|---|
| `enable_tracking=True`（デフォルト） | track 属性に従う | **常に記録** |
| `enable_tracking=False` | 記録なし | 記録なし |
| `check_duplicate=True`（デフォルト） | 適用 | 適用 |
| `enable_message_logging=True`（デフォルト） | 適用 | 適用 |

## CLI 実行と API 実行の違い

### CLI 実行

- `load_tasks_from_config()` が `TrackedExecutor` を組み込んだ `Program` を返す
- `track=True` のタスクは `TaskLog` に記録される
- 重複実行チェックや `psutil` 判定が働く

### API 実行（新設計）

- `execute_invoke_task()` が task を取得して直接実行する
- `api_enabled=True` チェックが必須（API 非公開タスク実行は許可されない）
- **`track` 属性の値に関わらず常に `TaskLog` を作成・更新**（`enable_tracking=True` の場合）
- `config.tasks.check_duplicate` / `block_without_psutil` / `enable_message_logging` の設定を API 実行でも適用する
- 監査とセキュリティの観点から、外部公開エンドポイント（API）では記録を強制する

#### なぜ API は常に記録するのか？

1. **監査ログ**: 外部からのタスク実行を全て記録する必要がある
2. **重複チェック**: 同時実行を防ぐため
3. **セキュリティ**: 実行履歴なしによる悪用防止

## 関連ガイド

- [Invoke 概要ガイド](./README.md)
- [TaskLog / Tracking ガイド](./tracked_task.md)
- [設定ガイド](./configuration.md)
