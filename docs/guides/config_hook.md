# fast-domain Config Hook Guide

## Current Basis

fast-domain の config hook 基盤は `basekit.config_hook` を直接利用します。
`FastDomainConfig` は `basekit.config_hook.Config` を継承し、`CONFIG_HOOK` 適用後に `config.init()` を実行します。
そのため、`config.py` の生値だけでは最終的な runtime 設定を判断できません。

`submod/repom/repom/config.py` は repom 固有設定の補助資料です。fast-domain の config hook 判断では、fast-domain guide と basekit 実装を基準にします。

## 概要

`fast_domain.config` は `FastDomainConfig` を組み立てた後に `CONFIG_HOOK` を適用し、
その後に `config.init()` を実行します。

つまり、`config.py` の生値だけでは最終的な runtime 設定は判断できません。

関連ファイル:

- `src/fast_domain/config.py`
- `src/fast_domain/config_hook.py`
- `basekit.config_hook`

## 関連ガイド

- [Feature Declaration Guide](./feature/feature_declaration_guide.md)

router / task / model の最終解決は feature declaration によるため、
config hook を読むときも declaration ベースの挙動を前提にしてください。

## files 設定の扱い

file 関連設定は `config.files` に集約されています。

主な項目:

- `config.files.upload_path`
- `config.files.upload_file_path`
- `config.files.upload_asset_path`
- `config.files.default_group`
- `config.files.max_file_size`
- `config.files.max_files_per_upload`
- `config.files.allowed_extensions`
- `config.files.allowed_mime_types`

実際の path 解決は `data_path` を踏まえて helper で行います。

例:

- `config.files.resolve_upload_path(config.data_path)`
- `config.files.resolve_upload_kind_path(config.data_path, "file")`
- `config.files.resolve_upload_kind_path(config.data_path, "asset")`

## 現在の upload layout

upload root 配下は用途別に分かれます。

```text
uploads/
  files/
    <group>/
  assets/
    <group>/
```

意味:

- 通常 file upload: `uploads/files/<group>/...`
- file-backed asset: `uploads/assets/<group>/...`

override がなければ default は次です。

- file root: `<data_path>/uploads/files`
- asset root: `<data_path>/uploads/assets`
- file default path: `<data_path>/uploads/files/general`

## hook で override できるもの

hook では shared root と split root のどちらも構成できます。

よく調整する項目:

- `config.data_path`
- `config.files.upload_path`
- `config.files.upload_file_path`
- `config.files.upload_asset_path`
- `config.files.default_group`

`config.init()` は hook 適用後の値を使って directory を解決します。

## feature 解決の考え方

`FastDomainConfig` では router / task / model の解決が複数ソースから行われます。

- 明示設定を先に読む
- feature による自動追加を後で適用する
- 重複は除去する

確認すべきメソッド:

- `config.get_router_paths()`
- `config.get_task_packages()`
- `config.get_model_locations()`

### router

- 生値: `config.router_paths`
- 自動追加: `feature_registry.py` の `router_path` / `router_path_attr`

### task

- 生値: `config.tasks.task_packages`
- 自動追加: `feature_registry.py` の `task_packages` / `task_packages_attr`

### model

- 生値: `config.model_locations`
- 自動追加: `feature_registry.py` の `model_locations` / `model_locations_attr`

最終的な挙動を確認したい場合は、生値ではなく `get_*` メソッドの結果で判断してください。

## 中間 service のポリシー

upload 系 service では、`upload_kind` と `group` の意味を service 側で解釈します。
中間設定が保存先を決めるため、service 利用側で `"uploads/..."` を直接組み立てないでください。

## hook 例

```python
def hook_config(config):
    config.router_paths = ["src.routes"]
    config.lifecycle_hooks.append("src.db:database_lifespan")
    config.server_port = 9000
    config.files.upload_path = "/app/shared_uploads"
    config.files.default_group = "anime"
    return config
```

split root の例:

```python
def hook_config(config):
    config.files.upload_path = "/app/shared_uploads"
    config.files.upload_asset_path = "/app/shared_uploads/assets"
    config.files.upload_file_path = "/app/shared_uploads/files"
    return config
```

## 設定値の override 推奨パターン

環境変数・TOML・その他の外部ソースで設定値を上書きする場合は、
**override の適用順を `hook_config()` 内に明示する** ことを推奨します。

```python
from fast_domain.config_hooks.assets import apply_asset_env_overrides
from my_app.config_hooks.assets import apply_asset_toml_overrides

def hook_config(config):
    ...
    apply_asset_env_overrides(config)   # 1. env を適用
    apply_asset_toml_overrides(config)  # 2. TOML を上書き（より優先度が高い）
    return config
```

この書き方により:

- どのソースから設定が読み込まれるかが一目でわかる
- 優先度（後に呼ばれた方が勝つ）がコードで表現される
- 各 override helper を独立して単体テストできる

### 優先度の決め方

| 順序（低 → 高） | 手法 | 向いている用途 |
|---|---|---|
| 1 | ハードコード | 変わらないデフォルト値 |
| 2 | `exec_env` 分岐 | 環境ごとの恒久的な差分 |
| 3 | env 変数 overlay | CI/CD・一時的な差し替え |
| 4 | TOML / ファイル overlay | プロジェクト固有の静的設定 |

**env より TOML を優先したい場合**は env → TOML の順に呼ぶ。
**env で実行時に上書きしたい場合**は TOML → env の順に呼ぶ。
どちらを優先するかを先に決めてから実装する。

### TOML overlay helper の配置

TOML 読み込みを伴う helper は `config_hooks/` の別ファイルに切り出し、
`config_hooks/assets.py`（env のみ）と依存を分離することを推奨します。

```text
config_hooks/
├── assets.py        # apply_asset_env_overrides（os のみ依存）
└── assets_toml.py   # apply_asset_toml_overrides（TOML ライブラリに依存）
```

- `config.py` の default だけで runtime を判断しない
- `config.files.*` は helper 経由で読む
- `config.get_router_paths()` / `config.get_task_packages()` / `config.get_model_locations()` を使って最終解決結果を確認する
- raw path 文字列だけでなく `resolve_*` helper も確認する

## 環境変数例

```env
CONFIG_HOOK=myproject.config_hook:hook_config
```

## Application Exposure Settings

The application factory reads docs/OpenAPI and CORS settings from
`FastDomainConfig` when explicit arguments are not passed to `create_app()`.
Production projects should set these values in `CONFIG_HOOK` instead of
depending on development defaults.

```python
def hook_config(config):
    config.exec_env = "production"
    config.docs_url = None
    config.redoc_url = None
    config.openapi_url = None
    config.cors_allow_origins = ["https://app.example.com"]
    return config
```

Relevant settings:

- `config.docs_url`
- `config.redoc_url`
- `config.openapi_url`
- `config.cors_allow_origins`
- `config.cors_allow_credentials`
- `config.cors_allow_methods`
- `config.cors_allow_headers`
- `config.cors_expose_headers`

See [Production Guide](./production.md) for the recommended production baseline.

## fast-domain Runtime Environment Overrides

`fast_domain.config_hook:hook_config` は起動時に次の環境変数を読み取り、
config 値を上書きします。コードを変更せずにポートや動作を切り替えたい場合に使います。

env → `hook_config()` → `config.*` → 利用先という流れで反映されます。
e2e スクリプト（`video_asset_verification_e2e.py` / `youtube_asset_download_e2e.py`）は
`config.server_port` を読んで接続先ポートを決定するため、
`FAST_DOMAIN_SERVER_PORT` を変えるだけで e2e の向き先を切り替えられます。

| 環境変数 | 対応する config 値 | 主な利用場面 |
|---|---|---|
| `FAST_DOMAIN_SERVER_PORT` | `config.server_port` | CI/CD でポート衝突を避ける・e2e スクリプトの接続先変更 |
| `FAST_DOMAIN_YOUTUBE_API_KEY` | `config.assets.youtube_api_key` | CI/CD で API キーを secret から注入する |
| `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` | `config.assets.purge_retention_days` | 検証環境で purge 保持期間を短縮する（`0` は使い捨て環境のみ） |
| `FAST_DOMAIN_ARQ_WORKER_MODULE` | `config.arq.worker_module` | invoke task から worker モジュールを切り替える |
| `FAST_DOMAIN_ARQ_CRON_ENABLED` | `config.arq.cron_enabled` | cron を有効化する（`1` / `true` / `yes` / `on`） |

### repom Redis runtime override

fast-domain の `hook_config()` は repom config 用の Redis 既定値として
`config.redis.port = 6381` を設定した後、repom が提供する
`repom.config_hooks.redis.apply_redis_env_overrides(config)` を呼び出します。

| Environment variable | Applied config value | Main use |
|---|---|---|
| `REDIS_PORT` | `config.redis.port` | Override the repom Redis port after fast-domain's local default is applied. |

### 設定例

CI/CD でポートと API キーを注入する場合:

```env
FAST_DOMAIN_SERVER_PORT=9000
FAST_DOMAIN_YOUTUBE_API_KEY=<secret>
```

e2e スクリプトを別ポートのサーバに向ける場合:

```bash
FAST_DOMAIN_SERVER_PORT=9000 uv run e2e video --cases all
```

cron を有効にして worker を起動する場合:

```bash
FAST_DOMAIN_ARQ_CRON_ENABLED=true FAST_DOMAIN_ARQ_WORKER_MODULE=myapp.worker uv run server
```

### 注意点

- これらの env は fast-domain 組み込みの `hook_config()` のみが読みます。
  downstream project の `hook_config()` では自動適用されません。
- downstream project で同様の env override が必要な場合は、
  project 側の `hook_config()` または `config_hooks/` の helper に同じパターンで追加してください。

## PostgreSQL / pgAdmin Docker Auto-start

The built-in `fast_domain.config_hook:hook_config` enables PostgreSQL Docker
auto-start for non-test environments:

```python
config.db.postgres_docker_auto_start = config.exec_env != "test"
config.db.postgres_docker_start_timeout = 30
```

When enabled and repom resolves `config.db_type == "postgres"`, the FastAPI app
lifecycle starts PostgreSQL and, when `config.pgadmin.container.enabled=True`,
pgAdmin before DB-backed startup work runs.

Disable this in production or when using an externally managed PostgreSQL
instance:

```python
def hook_config(config):
    if config.package_name == "fast_domain":
        config.db.postgres_docker_auto_start = False
    return config
```

See [PostgreSQL / pgAdmin Docker](./postgres_docker.md).

## fast-domain 組み込み apply helper（config_hooks/）

`src/fast_domain/config_hooks/` には、`hook_config()` が内部で呼び出す apply helper が
領域別に配置されています。

```text
src/fast_domain/
├── config_hook.py          # hook_config() の入口。CONFIG_HOOK の指定先
└── config_hooks/
    ├── __init__.py          # 空。再エクスポートは置かない
    ├── auth.py              # apply_auth_rs256_config
    ├── assets.py            # apply_asset_env_overrides
    └── model.py             # apply_model_settings
```

### 各 helper の役割

| ファイル | 関数 | 概要 |
|---|---|---|
| `config_hooks/auth.py` | `apply_auth_rs256_config(config)` | RS256 鍵ファイルが存在すれば auth 設定を適用する |
| `config_hooks/assets.py` | `apply_asset_env_overrides(config)` | `FAST_DOMAIN_YOUTUBE_API_KEY` / `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` を環境変数から上書きする |
| `config_hooks/model.py` | `apply_model_settings(config)` | `model_locations` / `allowed_package_prefixes` / `model_excluded_dirs` を設定する |

`config_hook.py` に残っている `_apply_server_env_overrides` は小さいため分割していません。

### downstream project での構成パターン

設定が増えた場合は、同じ方針で project 側の `config_hooks/` を切り出せます。

```text
src/<project>/
├── config_hook.py          # hook_config() の入口のみ
└── config_hooks/
    ├── __init__.py
    ├── auth.py
    └── assets.py
```

基本ルール:

- `CONFIG_HOOK` の指定先は `<project>.config_hook:hook_config` のまま変えない
- `hook_config()` は orchestrator として実行順序・`config.init()` 呼び出しを一手に担う
- `config_hooks/` の helper から `project.config` / `project.config_hook` を import しない（循環防止）
- `__init__.py` は空のままにする（再エクスポートを置かない）
- router path / task package / model location など一覧性が重要な設定は無理に切り出さなくてよい

Last updated: 2026-05-09
