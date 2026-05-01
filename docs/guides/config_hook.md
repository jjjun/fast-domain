# fast-domain Config Hook Guide

## 概要

`fast_domain.config` は `FastDomainConfig` を組み立てた後に `CONFIG_HOOK` を適用し、
その後に `config.init()` を実行します。

つまり、`config.py` の生値だけでは最終的な runtime 設定は判断できません。

関連ファイル:

- `src/fast_domain/config.py`
- `src/fast_domain/_/config_hook.py`
- `src/fast_domain/config_hook.py`

## 関連ガイド

- [Feature Declaration Guide](./feature/feature_declaration_guide.md)

router / task / model の最終解決は feature declaration によるため、
config hook を読むときも declaration ベースの挙動を前提にしてください。

## files 設定の扱い

file 関連設定は `config.files` に集約されています。

主な項目:

- `config.files.upload_path`
- `config.files.upload_general_path`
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
- `config.files.resolve_upload_general_path(config.data_path)`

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
- `config.log_path`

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

## 注意点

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

The built-in `fast_domain.config_hook:hook_config` supports these environment
overrides:

- `FAST_DOMAIN_SERVER_PORT`
  - overrides `config.server_port`
- `FAST_DOMAIN_YOUTUBE_API_KEY`
  - overrides `config.assets.youtube_api_key`
- `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS`
  - overrides `config.assets.purge_retention_days`; use `0` only in disposable
    verification environments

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

Last updated: 2026-04-25
