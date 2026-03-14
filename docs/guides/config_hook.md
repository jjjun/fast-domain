# Config Hook Guide for fast-domain

## 概要

fast-domain の設定は `src/fast_domain/config.py` で `FastDomainConfig` を生成し、その後に `CONFIG_HOOK` を適用して確定します。

初期化順序は次の通りです。

1. `FastDomainConfig()` を生成する
2. `config.root_path` を設定する
3. `get_config_from_hook(config)` を実行する
4. `config.init()` を実行する

`config.py` の定義だけでは最終設定は確定していません。利用側プロジェクトが `CONFIG_HOOK` で上書きした値が最終設定になります。

## 関連ファイル

- `src/fast_domain/config.py`
- `src/fast_domain/_/config_hook.py`
- `src/fast_domain/config_hook.py`
- `submod/repom/docs/guides/features/config_hook_guide.md`

## 現在の設定構造

`FastDomainConfig` は機能別の設定オブジェクトを持ちます。

- `config.auth`
- `config.arq`
- `config.tasks`
- `config.assets`
- `config.files`

ファイルアップロード関連の設定は `config.files` に集約されています。主な項目は以下です。

- `config.files.upload_path`
- `config.files.upload_general_path`
- `config.files.max_file_size`
- `config.files.max_files_per_upload`
- `config.files.allowed_extensions`
- `config.files.allowed_mime_types`

`upload_path` と `upload_general_path` は未設定でも動作し、その場合は `data_path` から自動解決されます。

- `config.files.resolve_upload_path(config.data_path)`
- `config.files.resolve_upload_general_path(config.data_path)`

## hook で影響を受ける値

`CONFIG_HOOK` で変更できるのは `router_paths` や `lifecycle_hooks` だけではありません。`root_path` や `data_path` も hook の結果に影響されます。

そのため、ファイル系の保存先も hook の影響を受けます。

- `config.data_path`
- `config.files.upload_path`
- `config.files.upload_general_path`
- `config.log_path`

`config.init()` は hook 適用後の値を前提にディレクトリを作成します。

## fast-domain 標準 hook の役割

`fast_domain.config_hook:hook_config` は主に次を行います。

- `root_path` の設定
- fast-domain / repom 共通の model discovery 設定
- `package_name == "fast_domain"` のときの Auth / Arq / Invoke の既定値設定
- `package_name == "repom"` のときの DB / Redis / pgAdmin の既定値設定

## 注意点

### `config.py` だけで最終値を判断しない

`config.py` に書かれた default 値は初期値です。利用側プロジェクトが hook で上書きしている可能性があります。

### ファイル保存先は `config.files.*` を見る

アップロード関連の設定を確認するときは、`config.upload_path` のような旧前提ではなく `config.files.*` を参照してください。

### hook は必ず `return config` する

`CONFIG_HOOK` で指定する関数は、変更後の `config` を必ず返す必要があります。

## 例

```python
def hook_config(config):
    config.router_paths = ["src.routes"]
    config.lifecycle_hooks.append("src.db:database_lifespan")
    config.server_port = 9000
    config.files.upload_path = "/app/shared_uploads"
    return config
```

```env
CONFIG_HOOK=myproject.config_hook:hook_config
```
