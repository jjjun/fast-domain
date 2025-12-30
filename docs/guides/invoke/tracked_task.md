# タスク追跡ガイド

`@tracked_task` デコレータを使用すると、invoke タスクの実行状態をデータベースに記録できます。

## 基本的な使い方

### 1. シンプルな追跡

```python
from invoke import task
from fast_domain.invoke import tracked_task

@task
@tracked_task()
def backup_database(c):
    """データベースをバックアップ"""
    c.run("pg_dump mydb > backup.sql")
```

実行すると、以下の情報がデータベースに記録されます：
- タスク名: `backup_database`
- 開始時刻: `created_at`
- 実行中フラグ: `is_running`
- プロセスID: `pid`
- 標準出力/標準エラー: `message`（`enable_message_logging=True` の場合、成功・失敗を問わずタスク実行中の出力がそのまま保存されます）
- エラー情報: `error_type`（エラー時のみ）、`option_json["traceback"]`（トレースバックはここに保存され、`message` は上書きされません）

### 2. オプション設定

```python
@task
@tracked_task(
    enable_message_logging=False,  # 標準出力を記録しない
    check_duplicate=True,           # 重複実行をチェック
    block_without_psutil=True,      # psutil が無い場合の重複チェック動作
    task_name="custom_backup"       # カスタムタスク名
)
def backup(c):
    c.run("backup-command")
```

## TaskLog モデル

タスクの実行状態は `TaskLog` モデルに保存されます：

```python
from fast_domain.invoke import TaskLog

# モデルフィールド
class TaskLog:
    id: int                    # 主キー
    task_name: str             # タスク名
    error_type: str            # エラータイプ（正常時は空文字）
    message: str               # 実行ログ（標準出力）
    option_json: dict | None   # オプション情報（JSON）
    is_running: bool           # 実行中フラグ
    pid: int                   # プロセスID
    created_at: datetime       # 作成日時（開始時刻）
```

## デコレータオプション

### enable_message_logging

標準出力と標準エラーをキャプチャして `message` フィールドに記録します（デフォルトで有効）。例外が発生しても **標準出力・標準エラーの内容は `message` にそのまま残り、トレースバックは `option_json["traceback"]` に保存** されるため、実行ログとエラー詳細を分離したまま保持できます。

```python
@task
@tracked_task(enable_message_logging=True)  # デフォルト
def with_logging(c):
    print("Starting task...")
    c.run("echo 'Hello World'")
    print("Task completed!")
    # message フィールドに全て記録される
```

```python
@task
@tracked_task(enable_message_logging=False)
def without_logging(c):
    print("This will NOT be saved to database")
    c.run("echo 'Not logged'")
    # message フィールドは空のまま
```

### check_duplicate

既に実行中のタスクがあるかチェックします（psutil 使用）。重複チェックと TaskLog 作成は同一トランザクションで行われ、行ロックが利用可能なDBでは `SELECT ... FOR UPDATE` により直近レコードをロックします。

```python
@task
@tracked_task(check_duplicate=True)  # デフォルト
def long_running_task(c):
    """このタスクは同時に1つしか実行できない"""
    import time
    time.sleep(60)
```

実行例：
```bash
# ターミナル1
$ poetry run invoke long-running-task
# 実行中...

# ターミナル2（同時実行）
$ poetry run invoke long-running-task
# TaskAlreadyRunningError: Task 'long_running_task' is already running (PID: 12345)
```

- psutil 利用可能: 直近の `is_running=True` レコードの PID を検証し、実際にプロセスが動いている場合はブロックします。
- psutil 不在: `block_without_psutil=True`（デフォルト）の場合、直近の `is_running=True` レコードがあると **PID 検証なしで重複実行をブロック** します。強制的に実行したい場合は `block_without_psutil=False` を指定してください（警告を出しつつ実行します）。

### task_name

データベースに記録するタスク名をカスタマイズします。

```python
@task
@tracked_task(task_name="prod_backup_v2")
def backup(c):
    """カスタム名で記録"""
    c.run("backup-command")
    # DB には "prod_backup_v2" として記録される
```

## コールバック機能

タスクのライフサイクルフックを設定できます。

### on_init: 初期化時

```python
def my_init(task_log_id, task_name):
    print(f"[INIT] Task {task_name} started (ID: {task_log_id})")
    # Slack に通知など

@task
@tracked_task(on_init=my_init)
def notify_task(c):
    c.run("some-command")
```

### on_cleanup: クリーンアップ時

```python
def my_cleanup(task_log_id, task_name):
    print(f"[CLEANUP] Task {task_name} finishing...")
    # 一時ファイル削除など

@task
@tracked_task(on_cleanup=my_cleanup)
def with_cleanup(c):
    c.run("create-temp-files")
    # on_cleanup が必ず呼ばれる
```

### on_done: 正常終了時

```python
def my_done(task_log_id, task_name):
    print(f"[DONE] Task {task_name} completed!")
    # 成功通知を送信

@task
@tracked_task(on_done=my_done)
def success_notify(c):
    c.run("important-task")
    # 正常終了時のみ my_done が呼ばれる
```

### on_error: エラー時

```python
def my_error(task_name, error_type, error_message, tb_message):
    print(f"[ERROR] Task {task_name} failed!")
    print(f"Error type: {error_type}")
    print(f"Error message: {error_message}")
    # エラー通知を送信

@task
@tracked_task(on_error=my_error)
def may_fail(c):
    c.run("risky-command")
    # エラー発生時に my_error が呼ばれる
```

### 全てのコールバックを使用

```python
def init_callback(task_log_id, task_name):
    print(f"[INIT] {task_name} started")

def cleanup_callback(task_log_id, task_name):
    print(f"[CLEANUP] {task_name} cleaning up")

def done_callback(task_log_id, task_name):
    print(f"[DONE] {task_name} succeeded")

def error_callback(task_name, error_type, error_message, tb_message):
    print(f"[ERROR] {task_name} failed: {error_message}")

@task
@tracked_task(
    on_init=init_callback,
    on_cleanup=cleanup_callback,
    on_done=done_callback,
    on_error=error_callback
)
def full_lifecycle(c):
    """全てのライフサイクルフックを持つタスク"""
    c.run("important-command")
```

実行例：
```bash
$ poetry run invoke full-lifecycle
[INIT] full_lifecycle started
# タスク実行...
[CLEANUP] full_lifecycle cleaning up
[DONE] full_lifecycle succeeded
```

## エラーハンドリング

### エラー情報の記録

タスク実行中に例外が発生すると、詳細情報が記録されます：

```python
@task
@tracked_task()
def failing_task(c):
    """意図的にエラーを発生させる"""
    raise ValueError("Something went wrong!")
```

記録される情報：
```python
task_log = TaskLog.query.filter_by(task_name="failing_task").first()
print(task_log.error_type)  # "ValueError"
print(task_log.message)     # 例外発生までの標準出力/標準エラー
print(task_log.option_json["traceback"])  # 完全なトレースバック
print(task_log.has_error)   # True
```

### エラー後の処理

```python
@task
@tracked_task(on_error=lambda *args: send_alert("Task failed!"))
def critical_task(c):
    try:
        c.run("critical-command")
    except Exception as e:
        # エラー情報は自動的に記録される
        # on_error コールバックも呼ばれる
        raise  # 例外を再発生させる
```

## データベースクエリ

### 実行履歴の取得

```python
from repom.database import DatabaseManager
from fast_domain.invoke import TaskLog

_db_manager = DatabaseManager()

# 最新の実行履歴
with _db_manager.get_sync_transaction() as session:
    logs = session.query(TaskLog)\
        .order_by(TaskLog.created_at.desc())\
        .limit(10)\
        .all()
    
    for log in logs:
        print(f"{log.task_name}: {log.created_at}")
        if log.has_error:
            print(f"  ERROR: {log.error_type}")
```

### 実行中タスクの確認

```python
# 現在実行中のタスク
with _db_manager.get_sync_transaction() as session:
    running = session.query(TaskLog)\
        .filter(TaskLog.is_running == True)\
        .all()
    
    for task in running:
        print(f"Running: {task.task_name} (PID: {task.pid})")
```

### エラー発生タスクの確認

```python
# エラーが発生したタスク
with _db_manager.get_sync_transaction() as session:
    errors = session.query(TaskLog)\
        .filter(TaskLog.error_type != '')\
        .order_by(TaskLog.created_at.desc())\
        .all()
    
    for task in errors:
        print(f"Failed: {task.task_name}")
        print(f"  Error: {task.error_type}")
        print(f"  Message: {task.message[:100]}...")
```

## パフォーマンス考慮事項

### 標準出力のキャプチャ

大量の出力がある場合、メモリ消費に注意：

```python
@task
@tracked_task(enable_message_logging=False)  # ログを無効化
def huge_output_task(c):
    """大量の出力を生成するタスク"""
    c.run("generate-millions-of-lines")
```

### データベース書き込み

各タスク実行で3回のDB書き込みが発生します：
1. タスク開始時（レコード作成）
2. タスク終了時（`enable_message_logging=True` の場合に message を更新）またはエラー時（message・error_type・option_json["traceback"] を保存）
3. finally 節（is_running 更新）

エラー時も同じ3回です（message はトレースバックで上書きされず、標準出力／標準エラーの内容が保持されます）。

## 高度な使い方

### カスタムメタデータの保存

```python
@task
@tracked_task()
def backup_with_metadata(c, target="production"):
    """メタデータ付きバックアップ"""
    from repom.database import DatabaseManager
    from fast_domain.invoke import TaskLog
    import os
    
    # バックアップ実行
    c.run(f"backup-{target}")
    
    # カスタムメタデータを保存
    _db_manager = DatabaseManager()
    with _db_manager.get_sync_transaction() as session:
        task = session.query(TaskLog)\
            .filter(TaskLog.pid == os.getpid())\
            .filter(TaskLog.is_running == True)\
            .first()
        
        if task:
            task.option_json = {
                "target": target,
                "backup_size": "1.2GB",
                "files_count": 12345
            }
```

### 条件付き追跡

```python
from fast_domain.config import config

def tracked_if_prod(func):
    """本番環境でのみ追跡"""
    if config.exec_env == 'prod':
        return tracked_task()(func)
    return func

@task
@tracked_if_prod
def deploy(c):
    """本番環境でのみログを記録"""
    c.run("deploy-app")
```

## トラブルシューティング

### psutil not installed

psutil がインストールされていない環境で直近の TaskLog が `is_running=True` の場合、デフォルトでは重複実行をブロックします。

- **推奨:** `poetry add psutil` でインストールし、実際のプロセス状態を検証できるようにする。
- **強制実行したい場合:** `@tracked_task(block_without_psutil=False)` を指定する（警告が出ますが実行されます）。

### DetachedInstanceError

コールバック内で `task_log` オブジェクトを使用しようとすると発生：

```python
# ❌ 間違い
def my_callback(task_log):
    print(task_log.task_name)  # DetachedInstanceError!

# ✅ 正しい
def my_callback(task_log_id, task_name):
    print(task_name)  # OK
    
    # DB から再取得する場合
    with _db_manager.get_sync_transaction() as session:
        task = session.query(TaskLog).get(task_log_id)
        print(task.message)  # OK
```

### テーブルが存在しない

```
OperationalError: no such table: task_logs
```

**解決策:**
初回実行時に自動的にテーブルが作成されます。repom の設定を確認してください。

## 次のステップ

- [設定ガイド](./configuration.md) - TaskConfig の詳細
- [タスクローダーガイド](./loader.md) - タスクの読み込み
