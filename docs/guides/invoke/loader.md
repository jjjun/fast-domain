# タスクローダーガイド

fast-domain は指定ディレクトリから invoke タスクを自動的に検出・読み込む機能を提供します。

## 基本的な使い方

### 1. デフォルト設定

fast-domain はデフォルトで `tasks/` ディレクトリからタスクを読み込みます：

```python
# tasks.py (プロジェクトルート)
from fast_domain.invoke import load_tasks_from_config

ns = load_tasks_from_config()
```

### 2. タスクファイルの作成

`tasks/` ディレクトリにタスクファイルを配置：

```python
# tasks/dev.py
from invoke import task

@task
def test(c, verbose=False):
    """テストを実行"""
    cmd = "poetry run pytest"
    if verbose:
        cmd += " -v"
    c.run(cmd)
```

### 3. タスクの実行

```bash
$ poetry run invoke --list
Available tasks:
  dev.test    テストを実行

$ poetry run invoke dev.test --verbose
```

## タスク名の変換

Python の関数名（snake_case）は自動的にケバブケース（kebab-case）に変換されます：

```python
@task
def old_files(c):  # -> old-files
    pass

@task
def send_email(c):  # -> send-email
    pass
```

実行時：
```bash
poetry run invoke cleanup.old-files
poetry run invoke report.send-email
```

## ディレクトリ構造とタスク名

### フラット構造（recursive=False）

```
tasks/
├── db.py         # db.migrate, db.rollback
├── dev.py        # dev.test, dev.lint
└── clean.py      # clean.all, clean.pycache
```

タスク名: `{ファイル名}.{関数名}`

### 再帰構造（recursive=True）

```
tasks/
├── database/
│   ├── migrate.py     # database.migrate.up, database.migrate.down
│   └── backup.py      # database.backup.full
└── dev/
    ├── test.py        # dev.test.unit, dev.test.integration
    └── lint.py        # dev.lint.check, dev.lint.fix
```

タスク名: `{ディレクトリパス}.{ファイル名}.{関数名}`

- サブディレクトリは OS のパス区切りに依存せず、常にドット（`.`）で連結されます。  
  例: `tasks/api/auth/login.py` → `api.auth.login.<タスク名>`

## API リファレンス

### load_tasks_from_config()

設定ベースでタスクを読み込みます。

```python
from fast_domain.invoke import load_tasks_from_config

ns = load_tasks_from_config()
```

**動作:**
1. `config.tasks.task_directory` からディレクトリを取得
2. 未設定の場合は `config.root_path` を使用
3. `config.tasks.recursive` に従ってタスクを探索
4. `config.tasks.namespace_name` で名前空間を設定

### load_tasks_from_directory()

直接ディレクトリを指定してタスクを読み込みます。

```python
from fast_domain.invoke import load_tasks_from_directory

ns = load_tasks_from_directory(
    directory="./tasks",
    recursive=True,
    namespace_name="mytasks"
)
```

**パラメータ:**
- `directory` (str | Path): タスクディレクトリ（必須）
- `recursive` (bool): 再帰探索（デフォルト: False）
- `namespace_name` (str | None): 最上位の名前空間名（デフォルト: None）

**戻り値:**
- `Collection`: invoke の Collection オブジェクト

## 設定例

### 例1: デフォルト設定

```python
# config.py (fast-domain 内部)
@dataclass
class TaskConfig:
    task_directory: str | None = field(default="tasks")
    recursive: bool = field(default=True)
    namespace_name: str | None = field(default=None)
```

### 例2: 親プロジェクトでの上書き

```python
# mine-py/config_hook.py
def hook_config(config):
    # タスクディレクトリを変更
    config.tasks.task_directory = "mine_tasks"
    config.tasks.recursive = False
    return config
```

### 例3: 環境変数での設定

```bash
# .env
CONFIG_HOOK=mine_py.config_hook:hook_config
```

## 高度な使い方

### カスタム名前空間

```python
from fast_domain.invoke import load_tasks_from_directory
from invoke import Collection

# 複数のディレクトリから読み込み
dev_tasks = load_tasks_from_directory("./tasks/dev", namespace_name="dev")
ops_tasks = load_tasks_from_directory("./tasks/ops", namespace_name="ops")

# 統合
ns = Collection()
ns.add_collection(dev_tasks)
ns.add_collection(ops_tasks)
```

### 条件付きタスク読み込み

```python
from fast_domain.invoke import load_tasks_from_config
from fast_domain.config import config

ns = load_tasks_from_config()

# 開発環境でのみ追加タスクを読み込み
if config.exec_env == 'dev':
    from tasks import debug_tasks
    ns.add_collection(debug_tasks)
```

## 除外ルール

以下のファイルは自動的に除外されます：

1. **`__init__.py`**: Python パッケージファイル
2. **`_` で始まるファイル**: プライベートファイル
3. **`tasks.py`**: エントリーポイントファイル（無限ループ防止）

```
tasks/
├── __init__.py          # 除外
├── _helper.py           # 除外
├── db.py                # 読み込まれる
└── dev.py               # 読み込まれる
```

## トラブルシューティング

### タスクが見つからない

```bash
$ poetry run invoke --list
No tasks found in collection 'tasks'!
```

**原因:**
- `task_directory` が間違っている
- タスクファイルに `@task` デコレータがない
- タスクディレクトリが存在しない

**解決策:**
```python
# config を確認
from fast_domain.config import config
print(config.tasks.task_directory)  # 正しいパスか確認
```

### タスク名が重複している

```python
# tasks/db.py
@task
def migrate(c):
    pass

# tasks/schema.py
@task
def migrate(c):  # 重複！
    pass
```

**解決策:**
- ファイル名を変更（`db.py` → `database.py`）
- 関数名を変更（`migrate` → `migrate_schema`）
- 名前空間を分ける（`recursive=True` + サブディレクトリ）

### 相対パスが解決されない

```python
# config_hook.py
config.tasks.task_directory = "./my_tasks"  # 相対パス
```

**動作:**
- 相対パスは自動的に `config.root_path` からの相対パスとして解決されます
- 最終的なパス: `{root_path}/my_tasks`

## パフォーマンス

### 大規模プロジェクト

数百のタスクファイルがある場合：

```python
# tasks.py
from fast_domain.invoke import load_tasks_from_directory

# 特定のディレクトリのみ読み込み
ns = load_tasks_from_directory(
    directory="./tasks/common",  # よく使うタスクのみ
    recursive=False  # サブディレクトリを探索しない
)
```

### キャッシング

invoke は自動的にタスクをキャッシュします。変更を反映するには：

```bash
# Python プロセスを再起動
poetry run invoke dev.test
```

## 次のステップ

- [タスク追跡ガイド](./tracked_task.md) - TrackedExecutor による実行状態の記録
- [設定ガイド](./configuration.md) - TaskConfig の詳細
