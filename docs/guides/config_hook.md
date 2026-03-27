# fast-domain 向け Config Hook ガイド

## 概要

`fast_domain.config` は `FastDomainConfig` を生成し、その後に `CONFIG_HOOK` を適用し、最後に `config.init()` を実行します。

そのため、`config.py` だけを見ても最終的な runtime 設定は確定しません。

関連ファイル:

- `src/fast_domain/config.py`
- `src/fast_domain/_/config_hook.py`
- `src/fast_domain/config_hook.py`

## 関連ガイド

- **[Feature Declaration Guide](./feature/feature_declaration_guide.md)** - router / task / model の自動登録システム

## file 関連の設定

file 関連の設定は `config.files` 配下にあります。

重要な項目:

- `config.files.upload_path`
- `config.files.upload_general_path`
- `config.files.upload_file_path`
- `config.files.upload_asset_path`
- `config.files.default_group`
- `config.files.max_file_size`
- `config.files.max_files_per_upload`
- `config.files.allowed_extensions`
- `config.files.allowed_mime_types`

明示設定がない場合は `data_path` から自動解決されます。

例:

- `config.files.resolve_upload_path(config.data_path)`
- `config.files.resolve_upload_kind_path(config.data_path, "file")`
- `config.files.resolve_upload_kind_path(config.data_path, "asset")`
- `config.files.resolve_upload_general_path(config.data_path)`

## 現在の upload レイアウト

現在は `upload_path` 配下が用途別に分かれます。

物理レイアウト:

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

明示 override がないときの default:

- file root: `<data_path>/uploads/files`
- asset root: `<data_path>/uploads/assets`
- file default path: `<data_path>/uploads/files/general`

## hook で override できるもの

hook では、shared root と split root の両方を上書きできます。

よく使う例:

- `config.data_path`
- `config.files.upload_path`
- `config.files.upload_file_path`
- `config.files.upload_asset_path`
- `config.files.default_group`
- `config.log_path`

`config.init()` は hook 適用後の値を前提に directory を作成します。

## feature 解決のマージ規則（router / task / model）

`FastDomainConfig` では、router / task / model の解決が共通方針で動作します。

- 手動設定を先に採用
- feature 自動追加を後で適用
- 重複は追加しない（deduplicate）

対応メソッド:

- `config.get_router_paths()`
- `config.get_task_packages()`
- `config.get_model_locations()`

### router

- 手動: `config.router_paths`
- 自動: `feature_registry.py` の `router_path` / `router_path_attr`

### task

- 手動: `config.tasks.task_packages`
- 自動: `feature_registry.py` の `task_packages` / `task_packages_attr`

### model

- 手動: `config.model_locations`
- 自動: `feature_registry.py` の `model_locations` / `model_locations_attr`

実務上は、値の最終形を直接組み立てるより、上記 `get_*` メソッドで解決後の値を確認してください。

## 中央ポリシー前提

現在の設計方針は次です。

- service は `upload_kind` と `group` の意味だけを宣言する
- 中央設定が物理保存先を決める

つまり service 側で `"uploads/..."` を直接組み立てる前提ではありません。

## hook の例

```python
def hook_config(config):
    config.router_paths = ["src.routes"]
    config.lifecycle_hooks.append("src.db:database_lifespan")
    config.server_port = 9000
    config.files.upload_path = "/app/shared_uploads"
    config.files.default_group = "anime"
    return config
```

split root を個別に上書きすることもできます。

```python
def hook_config(config):
    config.files.upload_path = "/app/shared_uploads"
    config.files.upload_asset_path = "/app/shared_uploads/assets"
    config.files.upload_file_path = "/app/shared_uploads/files"
    return config
```

## 実務上の注意

runtime 設定を確認するときは:

- `config.py` の default を最終値だと見なさない
- `config.files.*` を見る
- `config.get_router_paths()` / `config.get_task_packages()` / `config.get_model_locations()` を使って最終解決値を確認する
- raw 属性だけでなく `resolve_*` helper を優先する

## 環境変数例

```env
CONFIG_HOOK=myproject.config_hook:hook_config
```
