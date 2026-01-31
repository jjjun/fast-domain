# タスクローダーガイド

fast-domain は repom discovery を使用して、指定パッケージから invoke タスクを自動的に検出・読み込む機能を提供します。

## 基本的な使い方

### 1. パッケージベース（推奨）

**repom discovery を使用した安全で柔軟な方法です。**

```python
# config_hook.py
def hook_config(config):
    config.tasks.task_packages = "myapp.tasks"
    return config
```

```python
# tasks.py (プロジェクトルート)
from fast_domain.invoke import load_tasks_from_config

ns = load_tasks_from_config()
```

### 2. タスクファイルの作成

Python パッケージとしてタスクファイルを配置：

```python
# src/myapp/tasks/__init__.py
# 空でOK

# src/myapp/tasks/dev.py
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

### パッケージベース（推奨）

```
src/
└── myapp/
    └── tasks/                  # タスクパッケージ
        ├── __init__.py         # 空でOK
        ├── db.py               # db.migrate, db.rollback
        ├── dev.py              # dev.test, dev.lint
        └── ops/                # サブパッケージ
            ├── __init__.py     # 空でOK
            └── deploy.py       # ops.deploy.staging, ops.deploy.production
```

タスク名: `{モジュール名}.{関数名}` または `{サブパッケージ}.{モジュール名}.{関数名}`

**設定:**
```python
config.tasks.task_packages = "myapp.tasks"
```

### プロジェクトルートのパッケージ

```
tasks/                  # プロジェクトルートのパッケージ
├── __init__.py         # 空でOK
├── db.py               # db.migrate, db.rollback
└── dev.py              # dev.test, dev.lint
```

**設定:**
```python
config.tasks.task_packages = "tasks"
```

## API リファレンス

### load_tasks_from_config()

設定ベースでタスクを読み込みます（**推奨**）。

```python
from fast_domain.invoke import load_tasks_from_config
from invoke import Program

result = load_tasks_from_config()
ns = result.namespace if isinstance(result, Program) else result
```

**動作:**
1. `config.tasks.task_packages` からパッケージ名を取得
2. repom の `import_from_packages()` でパッケージをインポート
3. `sys.modules` から Task オブジェクトを収集
4. `config.tasks.namespace_name` で名前空間を設定
5. `config.tasks.enable_tracking=True` の場合は `TrackedExecutor` でラップした `Program` を返す

**戻り値:**
- `Collection`: `enable_tracking=False` の場合
- `Program`: `enable_tracking=True` の場合（TrackedExecutor 使用）

### get_task_packages()

`TaskConfig` から正規化されたタスクパッケージリストを取得します。

```python
from fast_domain.config import config

packages = config.tasks.get_task_packages()
# 例: ["myapp.tasks", "shared.tasks"]
```

**動作:**
- `task_packages` が文字列の場合はリストに変換
- `task_packages` がリストの場合はそのまま返す
- 未設定の場合は空リストを返す

## 設定例

### 例1: 単一パッケージ（推奨）

```python
# config_hook.py
def hook_config(config):
    config.tasks.task_packages = "myapp.tasks"
    return config
```

### 例2: 複数パッケージ

```python
# config_hook.py
def hook_config(config):
    config.tasks.task_packages = [
        "myapp.tasks",
        "shared.tasks",
        "ops.maintenance"
    ]
    return config
```

### 例3: プロジェクトルートのパッケージ

```python
# config_hook.py
def hook_config(config):
    # プロジェクトルートの tasks/ パッケージ
    config.tasks.task_packages = "tasks"
    return config
```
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

### 複数パッケージの統合

```python
from fast_domain.invoke import load_tasks_from_config
from fast_domain.config import config

# 複数パッケージを設定
config.tasks.task_packages = ["myapp.tasks", "shared.tasks"]

# 一括読み込み
ns = load_tasks_from_config()
```

### 条件付きタスク読み込み

```python
from fast_domain.invoke import load_tasks_from_config
from fast_domain.config import config

# 基本パッケージ
packages = ["myapp.tasks"]

# 開発環境でのみ追加パッケージを読み込み
if config.exec_env == 'dev':
    packages.append("myapp.debug_tasks")

config.tasks.task_packages = packages
ns = load_tasks_from_config()
```

## セキュリティ

### パッケージ検証

repom discovery はセキュリティ検証を実施します：

```python
# loader.py 内部
failures = import_from_packages(
    package_names=package_names,
    allowed_prefixes={'fast_domain.', 'src.', 'app.', 'myapp.', 'mine_py.'},
    fail_on_error=False
)
```

**検証内容:**
- `allowed_prefixes` で許可されたパッケージのみインポート
- 不正なパッケージはエラーとしてログに記録
- セキュリティリスクの高い動的インポートを防止

### カスタム許可プレフィックス

```python
# config_hook.py
def hook_config(config):
    # カスタムプレフィックスを追加したい場合は、
    # loader.py の allowed_prefixes を編集する必要があります
    config.tasks.task_packages = "mycompany.tasks"
    return config
```

## 除外ルール

以下のファイル/モジュールは自動的に除外されます：

1. **`_` で始まる属性**: プライベート属性・関数
2. **非 Task オブジェクト**: `isinstance(attr, Task)` でチェック
3. **`__file__` がないモジュール**: ビルトインモジュール

```python
# myapp/tasks/dev.py
from invoke import task

def _helper():  # 除外される（プライベート）
    pass

@task
def test(c):  # 読み込まれる
    pass

some_variable = 42  # 除外される（Task ではない）
```

## トラブルシューティング

### タスクが見つからない

```bash
$ poetry run invoke --list
No tasks found in collection!
```

**原因:**
- `task_packages` が設定されていない
- パッケージ名が間違っている
- タスクファイルに `@task` デコレータがない
- パッケージに `__init__.py` がない

**解決策:**
```python
# config を確認
from fast_domain.config import config
packages = config.tasks.get_task_packages()
print(f"Task packages: {packages}")

# パッケージが存在するか確認
import importlib
for pkg in packages:
    try:
        mod = importlib.import_module(pkg)
        print(f"✓ {pkg}: {mod.__file__}")
    except ImportError as e:
        print(f"✗ {pkg}: {e}")
```

### インポートエラー

```
✗ Failed to import task package 'myapp.tasks': ModuleNotFoundError: No module named 'myapp'
```

**原因:**
- パッケージがインストールされていない
- PYTHONPATH が正しく設定されていない
- `allowed_prefixes` で許可されていない

**解決策:**
```bash
# パッケージをインストール
poetry install

# または開発モードでインストール
poetry install --with dev
```

```python
# allowed_prefixes を確認（loader.py）
allowed_prefixes={'fast_domain.', 'src.', 'app.', 'myapp.', 'mine_py.'}
# 'mycompany.' を使いたい場合は loader.py を編集
```

### タスク名が重複している

```python
# myapp/tasks/db.py
@task
def migrate(c):
    pass

# myapp/tasks/schema.py
@task
def migrate(c):  # 重複！
    pass
```

**解決策:**
- 関数名を変更（`migrate` → `migrate_schema`）
- サブパッケージで分離（`db/migrate.py` と `schema/migrate.py`）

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

inconfig_hook.py
def hook_config(config):
    # よく使うタスクのみ指定
    config.tasks.task_packages = [
        "myapp.tasks.common",  # 頻繁に使用
        "myapp.tasks.db",      # よく使う
    ]
    # myapp.tasks.experimental は除外
    return config
```

### キャッシング

invoke と Python のインポートシステムは自動的にモジュールをキャッシュします。
変更を反映するには Python プロセスを再起動：

```bash
poetry run invoke dev.test
# タスクファイルを編集...
poetry run invoke dev.test  # 変更が反映される
```

## 旧式との比較

### ディレクトリベース（旧式）

```python
# ❌ 非推奨
config.tasks.task_directory = "tasks"
config.tasks.recursive = True
```

**デメリット:**
- セキュリティ検証なし
- ディレクトリ探索のオーバーヘッド
- Python のインポートシステムを活用できない

### パッケージベース（推奨）

```python
# ✅ 推奨
config.tasks.task_packages = "myapp.tasks"
```

**メリット:**
- ✅ repom discovery によるセキュリティ検証
- ✅ Python のインポートシステムを活用
- ✅ 複数パッケージに対応
- ✅ パッケージの依存関係を明示化
