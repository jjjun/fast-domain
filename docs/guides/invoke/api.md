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
  "task_log_id": null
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
  - API から見えるか、API 実行できるか
- `track`
  - TaskLog に記録するか

組み合わせ例:

| 設定 | 挙動 |
|---|---|
| `track=False, api_enabled=False` | CLI 専用、記録なし |
| `track=True, api_enabled=False` | CLI 専用、TaskLog 記録あり |
| `track=False, api_enabled=True` | API 公開あり、記録なし |
| `track=True, api_enabled=True` | API 公開あり、TaskLog 記録対象 |

## CLI 実行と API 実行の違い

### CLI 実行

- `load_tasks_from_config()` が `TrackedExecutor` を組み込んだ `Program` を返す
- `track=True` のタスクは `TaskLog` に記録される
- 重複実行チェックや `psutil` 判定が働く

### API 実行

- `execute_invoke_task()` が task を取得して直接実行する
- `api_enabled=True` チェックが必須
- 現状、API 実行時の TaskLog 記録は未完成の部分がある

## 関連ガイド

- [Invoke 概要ガイド](./README.md)
- [TaskLog / Tracking ガイド](./tracked_task.md)
- [設定ガイド](./configuration.md)
