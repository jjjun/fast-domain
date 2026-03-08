# タスク追跡ガイド

invoke タスクの実行状態をデータベースに記録したい場合は、`TrackedExecutor` を使って実行します。

## 基本的な使い方

### 1. 追跡を有効化

`config.tasks.enable_tracking = True` を設定すると、`load_tasks_from_config()` が
`TrackedExecutor` を使用する `Program` を返します。

```python
# config_hook.py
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

### 2. タスクの実行

```bash
poetry run invoke --list
poetry run invoke dev.test
```

## 追跡される情報

`TrackedExecutor` は **`@task(track=True)` が付いたタスクのみ** TaskLog を作成し、成功/失敗に応じて更新します。

### タスク単位の追跡制御

```python
from fast_domain.invoke import task

@task  # デフォルト: DB に保存しない（track=False）
def info(c):
    """DB接続不要な情報表示"""
    print("System info")

@task(track=True)  # DB に保存する
def backup(c):
    """バックアップ実行（履歴記録）"""
    c.run("poetry run backup-command")
```

### 記録される情報

- タスク名: `task_name`
- 開始時刻: `created_at`
- 実行中フラグ: `is_running`
- プロセスID: `pid`
- 標準出力/標準エラー: `message`（`enable_message_logging=True` の場合）
- エラー情報: `error_type` と `option_json["traceback"]`

## TaskLog モデル

タスクの実行状態は `TaskLog` モデルに保存されます。

```python
from fast_domain.invoke import TaskLog

class TaskLog:
    id: int
    task_name: str
    error_type: str
    message: str
    option_json: dict | None
    is_running: bool
    pid: int
    created_at: datetime
```

## 設定オプション

### enable_message_logging

標準出力と標準エラーをキャプチャして `message` フィールドに記録します（デフォルト有効）。

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    config.tasks.enable_message_logging = True
    return config
```

### check_duplicate

既に実行中のタスクがあるかチェックします（psutil 使用）。

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    config.tasks.check_duplicate = True
    return config
```

重複実行が検出されると `TaskAlreadyRunningError` が発生します。

```python
from fast_domain.invoke.executor import TaskAlreadyRunningError
```

### block_without_psutil

psutil が無い場合の重複チェック動作を制御します。

```python
def hook_config(config):
    config.tasks.enable_tracking = True
    config.tasks.block_without_psutil = False
    return config
```

- `True`（デフォルト）: 直近の `is_running=True` レコードがあると実行をブロック
- `False`: 警告を出しつつ実行を続行

## 運用フロー例

1. `config_hook` で `enable_tracking` を有効化
2. `tasks.py` で `load_tasks_from_config()` を呼び出す
3. invoke コマンドでタスク実行
4. TaskLog を監視・分析に利用
