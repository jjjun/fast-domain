# Invoke タスクランナー統合ガイド

fast-domain は [invoke](https://www.pyinvoke.org/) タスクランナーとの統合機能を提供します。

## 概要

invoke は Python のタスク実行・管理ツールで、make や rake のような機能を Python で実現します。fast-domain では以下の機能を提供します：

1. **自動タスクローダー**: 指定パッケージから invoke タスクを自動検出・読み込み（**repom discovery 使用**）
2. **タスク追跡**: タスクの実行状態をデータベースに記録
3. **設定ベース管理**: config.tasks による柔軟な設定

## 基本的な使い方

### 1. タスクの作成

Python パッケージとしてタスクファイルを作成：

```python
# src/myapp/tasks/dev.py
from fast_domain.invoke import task

@task
def test(c):
    """テストを実行"""
    c.run("poetry run pytest")

@task
def format(c):
    """コードをフォーマット"""
    c.run("poetry run black .")
```

または、プロジェクトルートの `tasks/` パッケージに配置：

```python
# tasks/__init__.py  # 空でOK
# tasks/dev.py
from fast_domain.invoke import task

@task
def test(c):
    """テストを実行"""
    c.run("poetry run pytest")
```

### 2. 設定ファイルでパッケージを指定

```python
# config_hook.py
def hook_config(config):
    # パッケージベースでタスクを指定（推奨）
    config.tasks.task_packages = ["myapp.tasks"]
    # または複数パッケージ
    config.tasks.task_packages = ["myapp.tasks", "shared.tasks"]
    return config
```

```bash
# .env
CONFIG_HOOK=myproject.config_hook:hook_config
```

### 3. タスクの実行

```bash
poetry run invoke --list        # タスク一覧表示
poetry run invoke dev.test      # テスト実行
poetry run invoke dev.format    # フォーマット実行
```

### 4. タスク追跡の有効化

タスクの実行状態をデータベースに記録したい場合は、`TrackedExecutor` を使って実行します。
`config.tasks.enable_tracking = True` を設定すると、`load_tasks_from_config` が自動的に
`TrackedExecutor` を使う `Program` を返します。

## API 経由のタスク一覧・実行

`config.tasks.enable = True` の場合、invoke 連携ルーターが有効になり、
`@task(api_enabled=True)` のタスクのみ API 経由で公開されます。

### タスク定義例

```python
from fast_domain.invoke import task

@task(track=True, api_enabled=True)
def backup(c, destination="/tmp/backup"):
        """バックアップを実行"""
        c.run(f"echo backup to {destination}")

@task(track=True)  # api_enabled=False (デフォルト)
def internal_maintenance(c):
        """内部メンテナンス（API 非公開）"""
        c.run("echo internal")
```

### エンドポイント

- `GET /tasks`
    - API 公開対象タスク一覧を返す
    - `api_enabled=True` のタスクのみ含まれる
- `POST /tasks/{task_name}/run`
    - 指定タスクを API 経由で実行する
    - リクエスト body の `parameters` をタスク引数として渡す

### 一覧取得例

```bash
curl -X GET http://localhost:8000/tasks
```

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

### 実行例

```bash
curl -X POST http://localhost:8000/tasks/backup/run \
    -H "Content-Type: application/json" \
    -d '{"parameters": {"destination": "/var/backups"}}'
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

### エラー仕様

- `404`: タスクが存在しない
- `403`: タスクは存在するが `api_enabled=False`
- `500`: 実行時エラー
```python
# config_hook.py
def hook_config(config):
### パッケージベース（推奨）

```
your-project/
├── src/
│   └── myapp/
│       └── tasks/          # タスクパッケージ
│           ├── __init__.py # 空でOK
│           ├── db.py       # データベース関連タスク
│           ├── dev.py      # 開発支援タスク
│           └── build.py    # ビルド・デプロイタスク
└── tasks.py                # invoke エントリーポイント
```

または

```
your-project/
├── tasks/              # プロジェクトルートのタスクパッケージ
│   ├── __init__.py     # 空でOK
│   ├── db.py          # データベース関連タスク
│   ├── dev.py         # 開発支援
```

```python
# tasks.py
from invoke import Program
from fast_domain.invoke import load_tasks_from_config

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

## ディレクトリ構成

```
your-project/
├── tasks/              # タスクディレクトリ（デフォルト）
│   ├── db.py          # データベース関連タスク
│   ├── dev.py         # 開発支援タスク
│   ├── clean.py       # クリーンアップタスク
│   └── build.py       # ビルド・デプロイタスク
└── tasks.py           # invoke エントリーポイント
```

## 主要機能

### タスクローダー

- **設定ベースのローディング**: `config.tasks` で柔軟に管理
- **パッケージ探索**: repom discovery で安全に検出
- **名前空間サポート**: タスクをグループ化

詳細: [タスクローダーガイド](./loader.md)

### タスク追跡

- **実行状態の記録**: 開始・終了時刻、実行中フラグ
- **標準出力キャプチャ**: コマンド出力を保存
- **エラー記録**: 例外情報を詳細に記録
- **重複実行防止**: 既に実行中のタスクを検出

詳細: [タスク追跡ガイド](./tracked_task.md)

### 設定管理

- **TaskConfig**: タスク関連設定を集約
- **config_hook 対応**: 親プロジェクトから設定を上書き可能
- **環境変数サポート**: CONFIG_HOOK で柔軟に設定

詳細: [設定ガイド](./configuration.md)

## 次のステップ

- [タスクローダーの詳細](./loader.md) - タスクの読み込み方法
- [タスク追跡の詳細](./tracked_task.md) - TrackedExecutor による実行状態の記録方法
- [設定の詳細](./configuration.md) - TaskConfig の使い方

## 参考資料

- [invoke 公式ドキュメント](https://docs.pyinvoke.org/)
- [fast-domain Architecture Vision](../architecture_vision.md)
