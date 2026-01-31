# 設定ガイド

invoke タスク機能の設定方法について説明します。

## TaskConfig

タスク関連の設定は `TaskConfig` で管理されます。

```python
@dataclass
class TaskConfig:
    """Invoke タスク統合の設定"""
    enable: bool = field(default=False)
    task_directory: str | None = field(default="tasks")  # 旧式（非推奨）
    task_packages: str | list[str] | None = field(default=None)  # 新式（推奨、repom discovery）
    recursive: bool = field(default=True)
    namespace_name: str | None = field(default=None)
    enable_tracking: bool = field(default=True)
    enable_message_logging: bool = field(default=True)
    check_duplicate: bool = field(default=True)
    block_without_psutil: bool = field(default=True)
```

## 推奨: task_packages（パッケージベース）

**repom discovery を使用した安全で柔軟な方法です。**

### 基本的な使い方

```python
# config_hook.py
def hook_config(config):
    # 単一パッケージ
    config.tasks.task_packages = "myapp.tasks"
    
    # または複数パッケージ
    config.tasks.task_packages = ["myapp.tasks", "shared.tasks"]
    
    return config
```

### 動作

1. repom の `import_from_packages()` を使用してパッケージをインポート
2. セキュリティ検証（`allowed_prefixes` によるチェック）
3. `sys.modules` から Task オブジェクトを収集
4. 名前空間を構築してコレクションに追加

### パッケージ構造例

```
your-project/
├── src/
│   └── myapp/
│       └── tasks/          # タスクパッケージ
│           ├── __init__.py # 空でOK
│           ├── db.py       # db.migrate, db.backup など
│           └── dev.py      # dev.test, dev.lint など
```

```python
# config_hook.py
config.tasks.task_packages = "myapp.tasks"
```

タスク名: `db.migrate`, `db.backup`, `dev.test`, `dev.lint`

## 非推奨: task_directory（ディレクトリベース）

**後方互換性のために残されていますが、`task_packages` の使用を推奨します。**

## enable

タスクルーターを自動登録するかどうか。

**デフォルト:** `False`

```python
# config_hook.py
def hook_config(config):
    config.tasks.enable = True  # タスク機能を有効化
    config.tasks.task_packages = "myapp.tasks"
    return config
```

`enable=True` の場合、`fast_domain.invoke` ルーターが自動的に登録され、
REST API 経由でタスクを実行できるようになります。

## task_packages（推奨）

タスクパッケージ名を指定します（repom discovery を使用）。

**デフォルト:** `None`

**値の種類:**
- 文字列: 単一パッケージ名
- リスト: 複数のパッケージ名
- `None`: タスクを読み込まない

```python
# 単一パッケージ
config.tasks.task_packages = "myapp.tasks"

# 複数パッケージ
config.tasks.task_packages = ["myapp.tasks", "shared.tasks", "ops.maintenance"]

# 読み込まない
config.tasks.task_packages = None
```

### メリット

- ✅ repom discovery によるセキュリティ検証
- ✅ 複数パッケージに対応
- ✅ Python のインポートシステムを活用
- ✅ パッケージの依存関係を明示化

## task_directory（旧式・非推奨）

## task_directory（旧式・非推奨）

**⚠️ 非推奨: `task_packages` の使用を推奨します。**

ディレクトリベースでタスクを読み込む場合に使用します。
後方互換性のために残されていますが、新規プロジェクトでは `task_packages` を使用してください。

**デフォルト:** `"tasks"`

```python
# 相対パス（推奨）
config.tasks.task_directory = "my_tasks"
# → {root_path}/my_tasks

# 絶対パス
config.tasks.task_directory = "/opt/project/tasks"
# → /opt/project/tasks
```

## enable_tracking

タスクの実行状態をデータベースに記録するかどうか。

**デフォルト:** `True`

```python
# 追跡を有効化（デフォルト）
config.tasks.enable_tracking = True

# 追跡を無効化
config.tasks.enable_tracking = False
```

`True` の場合、`load_tasks_from_config()` は `TrackedExecutor` を使用する `Program` を返します。

## enable_message_logging

標準出力/標準エラーをキャプチャして `TaskLog.message` に記録するかどうか。

**デフォルト:** `True`

```python
# メッセージ記録を有効化（デフォルト）
config.tasks.enable_message_logging = True

# メッセージ記録を無効化（実行状態のみ記録）
config.tasks.enable_message_logging = False
```

## check_duplicate

既に実行中のタスクがあるかチェックするかどうか（psutil 使用）。

**デフォルト:** `True`

```python
# 重複チェックを有効化（デフォルト）
config.tasks.check_duplicate = True

# 重複チェックを無効化
config.tasks.check_duplicate = False
```

重複実行が検出されると `TaskAlreadyRunningError` が発生します。

## block_without_psutil

psutil がない場合に重複実行をブロックするかどうか。

**デフォルト:** `True`

```python
# psutil なしでブロック（デフォルト）
config.tasks.block_without_psutil = True

# psutil なしで警告のみ
config.tasks.block_without_psutil = False
```

- `True`: 直近の `is_running=True` レコードがあると実行をブロック
- `False`: 警告を出しつつ実行を続行

### recursive（パッケージベースでは非推奨）

**⚠️ パッケージベースでは Python のパッケージ構造を使用するため、この設定は不要です。**

ディレクトリベース（旧式）でサブディレクトリを探索するかどうか。

**デフォルト:** `True`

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

### 1. config_hook で上書き（推奨）

親プロジェクトから設定を変更する場合：

```python
# mine-py/config_hook.py
def hook_config(config):
    """fast-domain の設定をカスタマイズ"""
    
    # タスクパッケージを設定
    config.tasks.task_packages = "mine_py.tasks"
    config.tasks.enable_tracking = True
    config.tasks.namespace_name = "mine"
    
    return config
```

```bash
# .env
CONFIG_HOOK=mine_py.config_hook:hook_config
```

### 2. config.py で直接設定

```python
# src/fast_domain/config.py
config = FastDomainConfig()
config.root_path = str(Path(__file__).parent.parent.parent)

# タスク設定をカスタマイズ
config.tasks.task_packages = "myapp.tasks"
config.tasks.enable_tracking = True
config.tasks.namespace_name = "myapp"

config.init()
```

### 3. プログラムから動的に変更

```python
from fast_domain.config import config

# 実行時に変更
config.tasks.task_packages = ["myapp.tasks", "debug.tasks"]
config.tasks.enable_tracking = False

# タスクを再読み込み
from fast_domain.invoke import load_tasks_from_config
ns = load_tasks_from_config()
```

## プロジェクト別の設定例

### fast-domain（フレームワーク本体）

```python
# デフォルト設定（パッケージベース）
enable = False  # デフォルトで無効
task_packages = None  # 未設定
enable_tracking = True  # 追跡は有効
```

```python
# デフォルト設定
task_directory = "tasks"           # サンプルタスク
recursive = True                   # サブディレクトリも探索
namespace_name = None              # 名前空間なし
```

タスク例:
- `build.install`
- `dev.test`
### mine-py（アプリケーション）

```python
# config_hook.py
def hook_config(config):
    config.tasks.task_packages = "mine_py.tasks"  # パッケージベース
    config.tasks.enable_tracking = True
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
    config.tasks.task_packages = ["service_a.tasks.ops", "shared.tasks"]
    config.tasks.enable_tracking = True
    config.tasks.namespace_name = "service-a"
    return config
```

タスク例:
- `service-a.ops.deploy-staging`
- `service-a.ops.deploy-production`
- `service-a.ops.health-check`

## パッケージベースの利点

### 1. セキュリティ

repom discovery による検証：
- `allowed_prefixes` で許可されたパッケージのみインポート
- 不正なパッケージはエラーとしてログに記録

### 2. Python のインポートシステム活用

- パッケージの依存関係を明示化
- `__init__.py` で初期化処理が可能
- IDE のコード補完・ジャンプが機能

### 3. 複数パッケージ対応

```python
config.tasks.task_packages = [
    "myapp.tasks.common",  # 共通タスク
    "myapp.tasks.db",      # DB タスク
    "shared.ops",          # 運用タスク
]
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
def setup_test_task_packages():
    """テスト環境用のタスクパッケージを設定"""
    config.tasks.task_packages = "tests.fixtures.invoke_tasks"
    config.tasks.enable_tracking = False  # テストでは追跡を無効化
    yield
```

## 設定の検証

現在の設定を確認：

```python
from fast_domain.config import config

print(f"Enable: {config.tasks.enable}")
print(f"Task packages: {config.tasks.get_task_packages()}")
print(f"Enable tracking: {config.tasks.enable_tracking}")
print(f"Namespace: {config.tasks.namespace_name}")
print(f"Root path: {config.root_path}")

# パッケージがインポート可能か確認
import importlib
for pkg in config.tasks.get_task_packages():
    try:
        mod = importlib.import_module(pkg)
        print(f"✓ {pkg}: {mod.__file__}")
    except ImportError as e:
        print(f"✗ {pkg}: {e}")
```

## ベストプラクティス

### 1. パッケージベースを使う（推奨）

```python
# ❌ 避ける（旧式）
config.tasks.task_directory = "tasks"

# ✅ 推奨（新式）
config.tasks.task_packages = "myapp.tasks"
```

### 2. プロジェクトごとに専用のパッケージ

```python
# ❌ 避ける（衝突しやすい）
config.tasks.task_packages = "tasks"  # 汎用的すぎる

# ✅ 推奨（明確）
config.tasks.task_packages = "myproject.tasks"
config.tasks.namespace_name = "myproject"
```

### 3. 複数パッケージを活用

```python
# ✅ 推奨（機能ごとに分離）
config.tasks.task_packages = [
    "myapp.tasks.common",  # 共通タスク
    "myapp.tasks.db",      # DB タスク
    "shared.ops",          # 運用タスク（共有）
]
```

### 4. 名前空間で衝突を回避

```python
# ❌ 名前空間なし（タスク名が衝突しやすい）
config.tasks.namespace_name = None
# deploy.staging （どのプロジェクト？）

# ✅ 名前空間あり
config.tasks.namespace_name = "service-a"
# service-a.deploy.staging （明確！）
```

### 5. config_hook を使う

```python
# ❌ fast-domain のコードを直接編集
# src/fast_domain/config.py を編集...

# ✅ config_hook で上書き（推奨）
# myproject/config_hook.py
def hook_config(config):
    config.tasks.task_packages = "myproject.tasks"
    config.tasks.enable_tracking = True
    return config
```

## トラブルシューティング

### パッケージが見つからない

```
✗ Failed to import task package 'myapp.tasks': ModuleNotFoundError
```

**原因:**
- パッケージ名が間違っている
- パッケージがインストールされていない
- `__init__.py` が存在しない

**解決策:**
```python
# パッケージがインポート可能か確認
import importlib
try:
    mod = importlib.import_module("myapp.tasks")
    print(f"✓ Package found: {mod.__file__}")
except ImportError as e:
    print(f"✗ Import failed: {e}")

# パッケージ構造を確認
# myapp/tasks/__init__.py が存在するか確認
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
print(f"Task packages: {config.tasks.get_task_packages()}")
print(f"Enable tracking: {config.tasks.enable_tracking}")
```

## 次のステップ

- [タスクローダーガイド](./loader.md) - タスクの読み込み方法
- [タスク追跡ガイド](./tracked_task.md) - TrackedExecutor による実行状態の記録
