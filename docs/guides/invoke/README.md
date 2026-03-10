# Invoke タスクランナー統合ガイド

fast-domain は [invoke](https://www.pyinvoke.org/) を使ったタスク定義、CLI 実行、TaskLog 記録、API 公開をサポートします。

## できること

1. Python パッケージから invoke タスクを自動ロードする
2. `@task(track=True)` のタスク実行を `TaskLog` に記録する
3. `@task(api_enabled=True)` のタスクだけを API 経由で公開する

## 基本フロー

1. タスクを `fast_domain.invoke.task` で定義する
2. `config.tasks.task_packages` でタスクパッケージを設定する
3. CLI では `tasks.py` から `load_tasks_from_config()` を呼ぶ
4. API を使う場合は `config.tasks.enable = True` を設定する

## タスク定義例

```python
from fast_domain.invoke import task


@task
def info(c):
    """設定情報を表示"""
    print("system info")


@task(track=True, api_enabled=True)
def backup(c, destination="/tmp/backup"):
    """バックアップを実行"""
    c.run(f"echo backup to {destination}")
```

## API エンドポイント一覧

`config.tasks.enable = True` の場合、invoke ルーターが有効になります。

- `GET /tasks`
  - `@task(api_enabled=True)` のタスク一覧を返す
- `POST /tasks/{task_name}/run`
  - 指定したタスクを API 経由で実行する
- `GET /tasks/logs`
  - `TaskLog` 一覧を返す
- `GET /tasks/logs/{log_id}`
  - `TaskLog` 詳細を返す

詳細は [API ガイド](./api.md) を参照してください。

## CLI 実行

```python
# tasks.py
from invoke import Program
from fast_domain.invoke import load_tasks_from_config

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

```bash
poetry run invoke --list
poetry run invoke backup --destination=/var/backups
```

## `track` と `api_enabled` の動作

### `track` 属性（CLI 実行に影響）
- `track=True`
  - CLI 実行時に `TrackedExecutor` が `TaskLog` を作成・更新する
  - **API 実行時は無視される**（API は常に記録）

### `api_enabled` 属性（API 公開に影響）
- `api_enabled=True`
  - `GET /tasks` に表示され、`POST /tasks/{task_name}/run` で実行可能になる
  - API からのみ見える

### 設計の組み合わせ

| track | api_enabled | CLI | API |
|---|---|---|---|
| False | False | 記録なし | 実行不可 |
| True | False | 記録する | 実行不可 |
| False | True | 記録なし | **記録される** |
| True | True | 記録する | 記録される |

**重要**: API 実行は外部公開エンドポイントであるため、`track` 属性に関わらず常に記録される（監査・重複チェック・セキュリティのため）

## 注意点（新設計）

- API から実行できるのは `@task(api_enabled=True)` のタスクのみです
- **API 実行は `track` 属性に関わらず `TaskLog` を常に記録します**（`enable_tracking=True` の場合）
  - 理由: 外部公開エンドポイントは監査ログ・重複チェック・セキュリティが必須
- `config.tasks.enable_tracking=False` でグローバルに記録を無効化できます
- 重複実行チェック（`check_duplicate`）は API でも常に適用されます

## 関連ガイド

- [API ガイド](./api.md)
- [ローダーガイド](./loader.md)
- [TaskLog / Tracking ガイド](./tracked_task.md)
- [設定ガイド](./configuration.md)

## 関連 Issue

- [Issue #017: invoke タスク単位で TaskLog 保存 on/off を制御できるようにする](../../issue/completed/017_task_level_invoke_tracking_control.md)
- [Issue #020: Invoke タスクの API 公開・実行可否をタスク定義で制御する](../../issue/completed/020_invoke_api_task_exposure_control.md)
