# 設定ガイド

invoke タスク機能の設定方法について説明します。

## TaskConfig

タスク関連の設定は `TaskConfig` で管理されます。

```python
@dataclass
class TaskConfig:
    """Invoke タスク統合の設定"""
    enable: bool = field(default=False)
    task_packages: str | list[str] | None = field(default=None)
    namespace_name: str | None = field(default=None)
    enable_tracking: bool = field(default=True)
    enable_message_logging: bool = field(default=True)
    max_stored_message_chars: int = field(default=65536)
    max_parameter_string_chars: int = field(default=16384)
    sync_timeout_seconds: float = field(default=300.0)
    sync_max_concurrency: int = field(default=4)
    check_duplicate: bool = field(default=True)
    block_without_psutil: bool = field(default=True)
    task_log_retention_days: int = field(default=30)
    enable_stale_task_reconciliation: bool = field(default=False)
    stale_task_timeout_grace_seconds: float = field(default=60.0)
    triage_rule_hooks: list[str] = field(default_factory=list)
```

`triage_rule_hooks` は、Task Log Triage に project 固有の rule を追加する callable を、
dotted path の list で指定する設定です。使い方は
[Invoke タスク機能ガイドの Task Log Triage](./README.md#task-log-triage) を参照してください。

## 推奨: task_packages（パッケージベース）

**basekit discovery を使用した安全で柔軟な方法です。**

### 基本的な使い方

```python
# config_hook.py
def hook_config(config):
    # 単一パッケージ
    config.tasks.task_packages = "myapp.tasks"
    
    # または複数パッケージ
    config.tasks.task_packages = ["myapp.tasks", "myapp.ops"]
    
    return config
```

### 動作

1. `basekit.discovery.import_from_packages()` を使用してパッケージをインポート
2. セキュリティ検証（許可 prefix によるチェック。[許可される package prefix](#許可される-package-prefix) 参照）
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

`enable=True` の場合、`fast_domain.invoke.api` ルーターが自動的に登録され、
REST API 経由でタスクを実行できるようになります。

### API エンドポイント（公開パス）

`enable=True` の場合、以下の API が有効になります。

- `GET /tasks`: `@task(api_enabled=True)` のタスク一覧を取得
- `POST /tasks/{task_name}/run`: 対象タスクを API 経由で実行
- `GET /tasks/health`: `api_enabled=True` のタスクと、`track=True` かつ `arq_cron` または
  `arq_random` を設定したタスクごとの health rollup を取得 (`api_enabled` で API 実行可否を判別)
- `GET /tasks/logs` / `GET /tasks/logs/{log_id}`: TaskLog の一覧 / 詳細を取得

補足:

- `/tasks` 配下の全 route は admin ロールのユーザーが必要です。`enable=True` で
  `config.auth.enable = False` のとき、`create_app()` は `RuntimeError` で起動に失敗します。
  詳細は [API ガイド](./api.md#前提設定) を参照してください。
- `api_enabled=False`（デフォルト）のタスクは API 一覧に出ず、実行もできません。
- タスク実行時は JSON body の `parameters` がタスク引数として渡されます。

## task_packages（推奨）

タスクパッケージ名を指定します（basekit discovery を使用）。

**デフォルト:** `None`

**値の種類:**
- 文字列: 単一パッケージ名
- リスト: 複数のパッケージ名
- `None`: タスクを読み込まない

```python
# 単一パッケージ
config.tasks.task_packages = "myapp.tasks"

# 複数パッケージ
config.tasks.task_packages = ["myapp.tasks", "myapp.ops", "myapp.maintenance"]

# 読み込まない
config.tasks.task_packages = None
```

### メリット

- ✅ basekit discovery によるセキュリティ検証
- ✅ 複数パッケージに対応
- ✅ Python のインポートシステムを活用
- ✅ パッケージの依存関係を明示化

### 許可される package prefix

loader が import する package は、組み込み prefix（`fast_domain.` / `src.` / `app.` /
`myapp.` / `tasks` / `tests.`）または `config.allowed_package_prefixes`（既定
`{"fast_domain."}`）に追加した prefix に合うものだけです。範囲外の package は import されず、
`ModuleNotFoundError` などの import 失敗と同じ discovery の失敗として扱われます。
`config.discovery_strict` が `False`（既定値）の場合は、`Failed to import task package ...` を
error log に記録して、その package の task だけを読み込みません。`True` の場合は
`DiscoveryStrictError` が送出され、CLI では `tasks.py` の読み込みが失敗し、API では起動時の
`task_registry_lifespan` で失敗して app が起動しません
（[ローダーガイド](./loader.md#許可される-package-prefix) 参照）。下流 project は `config_hook` で
prefix を追加します。

```python
def hook_config(config):
    config.allowed_package_prefixes.add("myproject.")
    config.tasks.task_packages = "myproject.tasks"
    return config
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
ただし invoke CLI はその `Program` を使わず、`tasks.py` の `namespace` だけを読み取ります。
CLI 実行を `TaskLog` に記録するには、`invoke.yaml` に
`tasks.executor_class: fast_domain.invoke.executor.TrackedExecutor` を指定する必要があります
（[TaskLog / Tracking ガイド](./tracked_task.md#cli-での-tracking-の有効化) 参照）。CLI では
`enable_tracking=True` かつ `track=True` の task を記録し、`enable_tracking=False` なら記録しません。
`resource=` を宣言した task は lock のため tracking 設定に関わらず記録します。API 実行では、
`mode=async` は `enable_tracking` に関わらず記録し、`mode=sync` は `enable_tracking=False` で記録しません。

`invoke.yaml` の `tasks.executor_class` は、`async def` で宣言した task 本体を CLI で実行するためにも
必要です。これは `enable_tracking` の値に関係しません。指定しないと、task 本体は実行されないまま、
`invoke` コマンドが終了コード 0 で終了します
（[Invoke タスク機能ガイド](./README.md#cli-実行の-tasklog-記録) 参照）。

## enable_message_logging

標準出力/標準エラーをキャプチャして `TaskLog.message` に記録するかどうか。

**デフォルト:** `True`

```python
# メッセージ記録を有効化（デフォルト）
config.tasks.enable_message_logging = True

# メッセージ記録を無効化（実行状態のみ記録）
config.tasks.enable_message_logging = False
```

## max_stored_message_chars

`TaskLog.message` に保存する stdout/stderr の最大文字数です。同期 API の
`stdout` / `stderr` レスポンスにも同じ上限が適用されます。

**デフォルト:** `65536`

上限を超える出力は先頭と末尾を残し、中央に
`...[message truncated]...` marker を入れて切り詰めます。

```python
config.tasks.max_stored_message_chars = 65536
config.tasks.max_stored_message_chars = 131072
```

## max_parameter_string_chars

Longest string, in characters, accepted in a task parameter value. A string
parameter or a string inside a list parameter that is longer is rejected with
HTTP 422 before a subprocess or an arq job is started.

**Default:** `16384`

```python
config.tasks.max_parameter_string_chars = 65536
```

A task echoes its parameters into captured output, and the parent process scans
that output for secrets while it drains the child's pipes, so the limit also
bounds how much attacker-chosen text one `POST /tasks/{task_name}/run` request
can feed into that scan. Raise it for tasks that take large string parameters,
such as a long `asset_ids` list.

The value must be a positive integer; any other value falls back to the default.
The same check runs wherever parameters are normalized, so `arq_cron` and
`arq_random` `parameters` and arq worker re-validation use the same limit. A
scheduled task whose declared parameters exceed it is handled like any other
invalid schedule parameter: skipped during worker registration, or a startup
failure when `config.discovery_strict` is set.

## sync_timeout_seconds

Hard runtime limit, in seconds, for synchronous API task execution.

**Default:** `300.0`

```python
config.tasks.sync_timeout_seconds = 120.0
```

When the limit is reached, fast-domain terminates the complete subprocess group,
records timeout metadata in `TaskLog.option_json`, and returns HTTP 504. Prefer
`mode=async` for long-running work.

## sync_max_concurrency

Maximum number of synchronous API task subprocesses running in one application
process.

**Default:** `4`

```python
config.tasks.sync_max_concurrency = 2
```

The quota is checked before a child process is started. Requests above the quota
return HTTP 429. This limit is process-local; deployments with multiple
application workers enforce it independently in each worker.
When arq is unavailable, `mode=async` requests fall back to synchronous
execution, so `sync_timeout_seconds` and `sync_max_concurrency` also apply to
those requests and may return HTTP 504 or HTTP 429.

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

- `False`: 警告を出しつつ実行を続行

## decorator の schedule metadata

スケジュール実行は `TaskConfig` の値ではなく、`@task(...)` decorator の metadata
として宣言します。worker は `config.tasks.task_packages` または feature declaration
で解決した task package から metadata を収集します。

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 12, "minute": 6})
def fixed_cleanup(c):
    ...


@task(track=True, arq_random={"runs": 5, "window": "1d"})
def random_crawl(c):
    ...
```

- `arq_cron`: 固定時刻の arq `cron()` 登録です。`hour` / `minute` などを指定します。
- `arq_random`: window ごとにランダム時刻で N 回実行する登録です。`runs` と
  `window` は必須です。`parameters` は任意の dict で、各 scheduled run に
  task 引数として渡されます。
- `arq_random.window` は `"1d"`、または `"12h"` / `"6h"` / `"1h"` のように 24 時間を
  割り切れる hour window を指定します。時刻計算は UTC 固定です。
- `arq_cron` と `arq_random` は同じ task に同時指定できません。同時指定すると
  decorator 評価時に `TypeError` になります。

`arq_random` は window 開始時に planner cron を実行し、`_defer_by` 付きの deferred
job を Redis に enqueue します。待機中の job は worker slot を占有しませんが、Redis
restart をまたいで保持するには Redis persistence が必要です。planner が window 開始時に
動かなかった場合、その window の random job は作成されません。また random 抽選のため、
実行時刻が近接する可能性があります。

## TaskLog retention cleanup

`TaskConfig` の `task_log_retention_days` を設定すると、retention cleanup task
`tasks.cleanup-task-logs` がこの値を使用します。

```python
config.tasks.task_log_retention_days = 30
config.tasks.task_log_retention_days = 15
```

CLI からは `--retention-days` で一時的にオーバーライドできます。
`--include-running` は CLI からの既定値で、定期 cron 実行では引数既定値のままとなります。

## Stale TaskLog reconciliation

Set `enable_stale_task_reconciliation` to enable the built-in
`tasks.reconcile-stale-task-logs` cron task. It runs every five minutes and
reuses normal active-task reconciliation to finalize logs whose ARQ job or
recorded process is no longer active.

```python
config.tasks.enable_stale_task_reconciliation = True
config.tasks.stale_task_timeout_grace_seconds = 60.0
```

Declared ARQ timeouts apply only to the matching ARQ execution path: `arq_job`
timeouts apply to API async logs with an `arq_job_id`, while `arq_cron` timeouts
(falling back to `arq_job` when omitted) apply to logs marked as cron executions.
A matching ARQ log older than its timeout plus
`stale_task_timeout_grace_seconds` is finalized before process probing. CLI and
sync API logs continue through PID probing without an ARQ timeout. Keep the
grace period large enough for normal cancellation and shutdown handling.

### namespace_name

root の `Collection` に渡す名前を指定します。**task 名には反映されません。**
invoke は root `Collection` の名前を無視し、API registry の task 名の組み立ても root の名前を
含めないためです。task 名は package 配下の module / sub-package 構成だけで決まります。

**デフォルト:** `None`

```python
config.tasks.namespace_name = None
# タスク名: db.migrate, dev.test

config.tasks.namespace_name = "mytasks"
# タスク名は同じ: db.migrate, dev.test（`mytasks.` は付かない）
```

task 名の衝突を避けたい場合は、module 名または sub-package 名で名前空間を分けてください。

## 設定の上書き

### 1. config_hook で上書き（推奨）

親プロジェクトから設定を変更する場合：

```python
# mine-py/config_hook.py
def hook_config(config):
    """fast-domain の設定をカスタマイズ"""
    
    # loader の import 許可 prefix に追加してからタスクパッケージを設定
    config.allowed_package_prefixes.add("mine_py.")
    config.tasks.task_packages = "mine_py.tasks"
    config.tasks.enable_tracking = True
    
    return config
```

```bash
# .env
CONFIG_HOOK=mine_py.config_hook:hook_config
```

### 2. プログラムから動的に変更

```python
from fast_domain.config import config

# 実行時に変更
config.tasks.task_packages = ["myapp.tasks", "myapp.debug"]
config.tasks.enable_tracking = False

# タスクを再読み込み
from fast_domain.invoke.loader import load_tasks_from_config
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
task_packages = None               # パッケージ未指定
namespace_name = None              # 名前空間なし
```

組み込みタスク例（`uv run invoke --list` で確認できます）:
- `tasks.refresh-registry`
- `tasks.cleanup-task-logs`
- `repom.backup` (毎日 12:00 UTC、timeout 900 秒)
- `repom.master-data-sync` (毎日 12:02 UTC)
- `tasks.list-cron`

`repom.backup` と `repom.master-data-sync` は `config.tasks.enable=True` の場合に登録されます。

### mine-py（アプリケーション）

```python
# config_hook.py
def hook_config(config):
    config.allowed_package_prefixes.add("mine_py.")
    config.tasks.task_packages = "mine_py.tasks"  # パッケージベース
    config.tasks.enable_tracking = True
    return config
```

タスク例（`mine_py/tasks/ops.py` と `reports.py` を置いた場合。module 名が namespace になる）:
- `ops.backup-database`
- `ops.sync-data`
- `reports.generate-report`

### マイクロサービス

```python
# service-a/config_hook.py
def hook_config(config):
    config.allowed_package_prefixes.add("service_a.")
    config.tasks.task_packages = ["service_a.tasks.ops", "service_a.tasks.shared"]
    config.tasks.enable_tracking = True
    return config
```

タスク例（`service_a/tasks/ops/deploy.py` と `health.py` を置いた場合）:
- `deploy.deploy-staging`
- `deploy.deploy-production`
- `health.check`

## パッケージベースの利点

### 1. セキュリティ

basekit discovery による検証:
- 組み込み prefix と `config.allowed_package_prefixes` で許可されたパッケージのみインポート
  （[許可される package prefix](#許可される-package-prefix) 参照）
- 許可 prefix 外のパッケージはインポートせず、通常の import エラーと同じ discovery の失敗として扱う
  （`config.discovery_strict` が `False` ならエラーログに記録してそのパッケージを読み飛ばし、
  `True` なら `DiscoveryStrictError` を送出）

### 2. Python のインポートシステム活用

- パッケージの依存関係を明示化
- `__init__.py` で初期化処理が可能
- IDE のコード補完・ジャンプが機能

### 3. 複数パッケージ対応

```python
config.tasks.task_packages = [
    "myapp.tasks.common",  # 共通タスク
    "myapp.tasks.db",      # DB タスク
    "myapp.ops",           # 運用タスク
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
    config.allowed_package_prefixes.add("myproject.")
    config.tasks.task_packages = "myproject.tasks"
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
from repom.exec_env import is_prod_exec_env

@task
def deploy(c):
    if is_prod_exec_env(config.exec_env):
        c.run("deploy-to-production")
    else:
        c.run("deploy-to-staging")
```

repom の更新で `EXEC_ENV=production` は本番環境として正規化され、PostgreSQL の既定データベース名が変わる場合があります。
不明な値の既定値も変更されます。アップグレード前に確認する点は
[Production Guide](../production.md#repom-exec_env-upgrade-note)を参照してください。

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
print(f"Task packages: {config.get_task_packages()}")
print(f"Enable tracking: {config.tasks.enable_tracking}")
print(f"Namespace: {config.tasks.namespace_name}")
print(f"Root path: {config.root_path}")

# パッケージがインポート可能か確認
import importlib
for pkg in config.get_task_packages():
    try:
        mod = importlib.import_module(pkg)
        print(f"✓ {pkg}: {mod.__file__}")
    except ImportError as e:
        print(f"✗ {pkg}: {e}")
```

## ベストプラクティス

### 1. パッケージベースを使う（推奨）

```python
# ✅ 推奨
config.tasks.task_packages = "myapp.tasks"
```

### 2. プロジェクトごとに専用のパッケージ

```python
# ❌ 避ける（衝突しやすい）
config.tasks.task_packages = "tasks"  # 汎用的すぎる

# ✅ 推奨（明確。myproject. は config.allowed_package_prefixes に追加しておく）
config.tasks.task_packages = "myproject.tasks"
```

### 3. 複数パッケージを活用

```python
# ✅ 推奨（機能ごとに分離）
config.tasks.task_packages = [
    "myapp.tasks.common",  # 共通タスク
    "myapp.tasks.db",      # DB タスク
    "myapp.ops",           # 運用タスク（共有）
]
```

### 4. module / sub-package で衝突を回避

`namespace_name` は task 名に反映されないため、名前空間は module 名と sub-package で分けます。

```text
# ❌ 汎用的な module 名（複数 package で同じ名前になると task が置き換わる）
myapp/tasks/deploy.py   -> deploy.staging

# ✅ sub-package で分ける
myapp/tasks/service_a/deploy.py   -> service_a.deploy.staging
```

### 5. config_hook を使う

```python
# ❌ fast-domain のコードを直接編集
# src/fast_domain/config.py を編集...

# ✅ config_hook で上書き（推奨）
# myproject/config_hook.py
def hook_config(config):
    config.allowed_package_prefixes.add("myproject.")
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
print(f"Task packages: {config.get_task_packages()}")
print(f"Enable tracking: {config.tasks.enable_tracking}")
```

## 次のステップ

- [タスクローダーガイド](./loader.md) - タスクの読み込み方法
- [タスク追跡ガイド](./tracked_task.md) - TrackedExecutor による実行状態の記録
