# Files Guide

`fast_domain.files` は、通常ファイル upload と配信のための共通機能です。  
assets 用ファイル保存とは分離され、`files/<group>/...` を基準に扱います。

## 現在の構成

- config: `src/fast_domain/files/config.py`
- routers: `src/fast_domain/files/routers.py`
- service: `src/fast_domain/files/service.py`
- storage: `src/fast_domain/files/storage/`

## 現在の API

### `POST /files/upload`

現在は admin 限定 endpoint です。

multipart upload を受け取り、通常ファイルとして保存します。

入力:

- `file`: 必須
- `group`: 任意

`group` 未指定時は `config.files.default_group` が使われます。

### `GET /files/{file_path:path}`

現在は admin 限定 endpoint です。

保存済みファイルを返します。  
path traversal を避けるため、upload root 配下かどうかを検証します。

期待値:

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200`

## 保存レイアウト

通常ファイルは次のレイアウトで管理します。

```text
<upload_root>/
  files/
    <group>/
```

相対 path の例:

- `files/general/manual.pdf`
- `files/anime/poster.png`

assets は別レイアウトです。

```text
<upload_root>/
  assets/
    <group>/
```

この分離は `config.files.resolve_upload_kind_path(...)` で解決されます。

## 関連設定

`config.files` 配下の主な項目:

- `upload_path`
- `upload_general_path`
- `upload_file_path`
- `upload_asset_path`
- `default_group`
- `max_file_size`
- `max_files_per_upload`
- `allowed_extensions`
- `allowed_mime_types`

詳細な path 解決の考え方は [Config Hook Guide](../config_hook.md) も参照してください。

## 実装上の注意

- ファイル保存先は `config.files.*` と `config.data_path` の両方に依存する
- 旧来の `config.upload_path` 前提では判断しない
- assets 用の保存先とは分離されるため、`upload_kind="file"` と `upload_kind="asset"` を混同しない

## 関連テスト

- `tests/integration_tests/test_file_upload_routes.py`
- `tests/unit_tests/test_config.py`

## 関連ガイド

- [Config Hook Guide](../config_hook.md)
- [Assets Guide](../assets/README.md)
