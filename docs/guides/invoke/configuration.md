# 設定ガイド

invoke タスク機能の設定方法について説明します。

## TaskConfig

タスク関連の設定は `TaskConfig` で管理されます。

```python
@dataclass
class TaskConfig:
    """Invoke タスク統合の設定"""
    task_directory: str | None = field(default="tasks")
    recursive: bool = field(default=True)
    namespace_name: str | None = field(default=None)
```

### task_directory

タスクファイルが配置されているディレクトリを指定します。

**デフォルト:** `"tasks"`

**値の種類:**
- 相対パス: `config.root_path` からの相対パス
- 絶対パス: そのまま使用
- `None`: `config.root_path` を使用

```python
# 相対パス（推奨）
config.tasks.task_directory = "my_tasks"
# → {root_path}/my_tasks

# 絶対パス
config.tasks.task_directory = "/opt/project/tasks"
# → /opt/project/tasks

# None の場合
config.tasks.task_directory = None
# → {root_path}
```

### recursive

サブディレクトリも再帰的に探索するかどうか。

**デフォルト:** `True`

```python
# 再帰探索を有効化（デフォルト）
config.tasks.recursive = True

tasks/
├── database/
│   ├── migrate.py    # 読み込まれる
│   └── backup.py     # 読み込まれる
├── dev/
│   └── test.py       # 読み込まれる
└── clean.py          # 読み込まれる

# 再帰探索を無効化
config.tasks.recursive = False

tasks/
├── database/         # 無視される
├── dev/              # 無視される
└── clean.py          # 読み込まれる
```

### namespace_name

最上位の名前空間名を指定します。

**デフォルト:** `None`

```python
# 名前空間なし（デフォルト）
config.tasks.namespace_name = None
# タスク名: db.migrate, dev.test

# 名前空間あり
config.tasks.namespace_name = "mytasks"
# タスク名: mytasks.db.migrate, mytasks.dev.test
```

## 設定の上書き

### 1. config.py で直接設定

```python
# src/fast_domain/config.py
config = FastDomainConfig()
config.root_path = str(Path(__file__).parent.parent.parent)

# タスク設定をカスタマイズ
config.tasks.task_directory = "custom_tasks"
config.tasks.recursive = False
config.tasks.namespace_name = "myapp"

config.init()
```

### 2. config_hook で上書き

親プロジェクトから設定を変更する場合：

```python
# mine-py/config_hook.py
def hook_config(config):
    """fast-domain の設定をカスタマイズ"""
    
    # タスクディレクトリを変更
    config.tasks.task_directory = "mine_tasks"
    config.tasks.recursive = True
    config.tasks.namespace_name = "mine"
    
    return config
```

```bash
# .env
CONFIG_HOOK=mine_py.config_hook:hook_config
```

### 3. プログラムから動的に変更

```python
from fast_domain.config import config

# 実行時に変更
config.tasks.task_directory = "temp_tasks"
config.tasks.recursive = False

# タスクを再読み込み
from fast_domain.invoke import load_tasks_from_config
ns = load_tasks_from_config()
```

## プロジェクト別の設定例

### fast-domain（フレームワーク本体）

```python
# デフォルト設定
task_directory = "tasks"           # サンプルタスク
recursive = True                   # サブディレクトリも探索
namespace_name = None              # 名前空間なし
```

タスク例:
- `build.install`
- `dev.test`
- `clean.pycache`
- `tracked.simple-tracked`

### mine-py（アプリケーション）

```python
# config_hook.py
def hook_config(config):
    config.tasks.task_directory = "mine_tasks"
    config.tasks.recursive = False  # フラット構造
    config.tasks.namespace_name = "mine"
    return config
```

タスク例:
- `mine.backup-database`
- `mine.sync-data`
- `mine.generate-report`

### マイクロサービス

```python
# service-a/config_hook.py
def hook_config(config):
    config.tasks.task_directory = "ops/tasks"
    config.tasks.recursive = True
    config.tasks.namespace_name = "service-a"
    return config
```

タスク例:
- `service-a.deploy.staging`
- `service-a.deploy.production`
- `service-a.health.check`

## root_path との関係

`task_directory` が相対パスの場合、`root_path` を基準に解決されます。

```python
# fast-domain の場合
config.root_path = "/path/to/fast-domain"
config.tasks.task_directory = "tasks"
# → /path/to/fast-domain/tasks

# mine-py の場合（config_hook 経由）
config.root_path = "/path/to/mine-py"  # config_hook で設定
config.tasks.task_directory = "mine_tasks"
# → /path/to/mine-py/mine_tasks
```

## 環境変数

### CONFIG_HOOK

config_hook 関数のパスを指定：

```bash
# .env
CONFIG_HOOK=myproject.hooks:config_hook
```

```python
# myproject/hooks.py
def config_hook(config):
    config.tasks.task_directory = "project_tasks"
    return config
```

### EXEC_ENV

実行環境を指定（タスク内で参照可能）：

```bash
# .env
EXEC_ENV=production
```

```python
from fast_domain.config import config

@task
def deploy(c):
    if config.exec_env == "production":
        c.run("deploy-to-production")
    else:
        c.run("deploy-to-staging")
```

## テスト環境の設定

テスト時は `conftest.py` で設定を上書きします：

```python
# tests/conftest.py
import pytest
from fast_domain.config import config

@pytest.fixture(autouse=True, scope="session")
def setup_test_task_directory():
    """テスト環境用のタスクディレクトリを設定"""
    config.tasks.task_directory = "tests/fixtures/invoke_tasks"
    config.tasks.recursive = False
    yield
```

## 設定の検証

現在の設定を確認：

```python
from fast_domain.config import config

print(f"Task directory: {config.tasks.task_directory}")
print(f"Recursive: {config.tasks.recursive}")
print(f"Namespace: {config.tasks.namespace_name}")
print(f"Root path: {config.root_path}")

# 実際に解決されるパス
from pathlib import Path
if config.tasks.task_directory:
    task_dir = Path(config.tasks.task_directory)
    if not task_dir.is_absolute():
        task_dir = Path(config.root_path) / task_dir
    print(f"Resolved path: {task_dir}")
```

## ベストプラクティス

### 1. プロジェクトごとに専用のディレクトリ

```python
# ❌ 避ける
config.tasks.task_directory = "tasks"  # 複数プロジェクトで衝突

# ✅ 推奨
config.tasks.task_directory = "myproject_tasks"
config.tasks.namespace_name = "myproject"
```

### 2. 再帰探索は必要な時だけ

```python
# ❌ 不要な再帰探索
config.tasks.recursive = True  # 10個のファイルしかないのに

# ✅ フラット構造で十分
config.tasks.recursive = False
```

### 3. 名前空間で衝突を回避

```python
# ❌ 名前空間なし（タスク名が衝突しやすい）
config.tasks.namespace_name = None
# deploy.staging （どのプロジェクト？）

# ✅ 名前空間あり
config.tasks.namespace_name = "service-a"
# service-a.deploy.staging （明確！）
```

### 4. config_hook を使う

```python
# ❌ fast-domain のコードを直接編集
# src/fast_domain/config.py を編集...

# ✅ config_hook で上書き
# myproject/config_hook.py
def hook_config(config):
    config.tasks.task_directory = "myproject_tasks"
    return config
```

## トラブルシューティング

### タスクディレクトリが見つからない

```
Task directory does not exist: /path/to/tasks
```

**原因:**
- `task_directory` のパスが間違っている
- ディレクトリが存在しない

**解決策:**
```python
# パスを確認
from fast_domain.config import config
from pathlib import Path

task_dir = Path(config.tasks.task_directory)
if not task_dir.is_absolute():
    task_dir = Path(config.root_path) / task_dir

print(f"Looking for tasks in: {task_dir}")
print(f"Exists: {task_dir.exists()}")
```

### 設定が反映されない

**原因:**
- config_hook の関数名が間違っている
- CONFIG_HOOK 環境変数が設定されていない
- .env ファイルが読み込まれていない

**解決策:**
```python
# 環境変数を確認
import os
print(f"CONFIG_HOOK: {os.getenv('CONFIG_HOOK')}")

# config を確認
from fast_domain.config import config
print(f"Task directory: {config.tasks.task_directory}")
```

## 次のステップ

- [タスクローダーガイド](./loader.md) - タスクの読み込み方法
- [タスク追跡ガイド](./tracked_task.md) - 実行状態の記録
