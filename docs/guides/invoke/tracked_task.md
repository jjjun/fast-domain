# Invoke TaskLog / Tracking ガイド

このガイドでは、invoke タスク実行時の `TaskLog` 保存と `TrackedExecutor` の挙動を説明します。

API エンドポイントの使い方は [API ガイド](./api.md) を参照してください。

## 概要

`config.tasks.enable_tracking = True` の場合、以下の動作をします：

**CLI 実行**: `load_tasks_from_config()` が返す `TrackedExecutor` が `@task(track=True)` のタスクを `TaskLog` に保存する

**API 実行**: `execute_invoke_task()` が **全てのタスク** を `TaskLog` に保存する（`@task(api_enabled=True)` 対象）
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
    c.run("poetry run backup-command")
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
- `created_at`
- `is_running`
- `pid`
- `message`
- `error_type`
- `option_json["traceback"]`

`message` には、設定次第で標準出力と標準エラーが入ります。

## 実行成功時の流れ

1. Task 実行前に `TaskLog` を作成する
2. `is_running=True` で開始する
3. 実行中の出力を `message` に蓄積する
4. 正常終了後に成功状態へ更新する
5. 最後に `is_running=False` に戻す

## 実行失敗時の流れ

1. 実行中に例外が発生する
2. `error_type` を保存する
3. traceback を `option_json["traceback"]` に保存する
4. 最後に `is_running=False` に戻す

## 重複実行チェック

`config.tasks.check_duplicate = True` の場合、同じ task の直近ログを見て重複実行を防ぎます。

- 直近ログが `is_running=True`
- かつ対象プロセスが本当に生存している

この条件なら `TaskAlreadyRunningError` を発生させます。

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
poetry run invoke --list
poetry run invoke backup
```

## 注意点

- API から実行可能なのは `api_enabled=True` のタスクのみです
- `track=False` のタスクは CLI/API どちらでも TaskLog を作成しません
- API から TaskLog を参照する方法は [API ガイド](./api.md) を参照してください

## 関連ガイド

- [Invoke 概要ガイド](./README.md)
- [API ガイド](./api.md)
- [設定ガイド](./configuration.md)
