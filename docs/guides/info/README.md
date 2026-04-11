# Runtime Info Guide

`fast_domain.info` は runtime 情報を確認するための feature です。主な入口は `GET /info` API と `fast-domain-info` CLI です。

## 実装の入口

- config: `src/fast_domain/info/config.py`
- API: `src/fast_domain/info/api/routes.py`
- service: `src/fast_domain/info/service.py`
- tasks: `src/fast_domain/info/tasks/`

## feature の有効化

`info` は feature declaration ベースで有効化されます。

```python
config.info.enable = True
```

`config.info.enable = True` と `config.info.router_path` により、router discovery で `/info` が登録されます。設定判断は `config.py` の生値だけでなく、`config_hook` を通した最終設定で行ってください。

## API

### `GET /info`

admin 専用 endpoint です。

期待する認可:

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200`

主なレスポンス項目:

- `app`
  - `root_path`
  - `data_path`
  - `tasks_enabled`
  - `assets_enabled`
  - `auth_enabled`
  - `arq_enabled`
  - `task_log_count`
- `database`
  - `backend`
  - `target`
  - `size_bytes`
  - `size_text`
  - `status`
- `assets`
  - `enabled`
  - `upload_root`
  - `filesystem_size_bytes`
  - `filesystem_size_text`
  - `filesystem_file_count`
  - `filesystem_cache_refresh_at`
  - `status`

`assets.filesystem_cache_refresh_at` は assets upload root の filesystem 集計 cache が次に更新される予定時刻です。UTC の ISO 8601 文字列で返ります。

### query parameter

- `include_assets_fs`
  - 既定値は `true`
  - `false` のときは assets upload root の filesystem 走査を行いません
  - `false` のとき `filesystem_*` は `0`、`filesystem_cache_refresh_at` は `null` です
- `include_database_size`
  - 既定値は `false`
  - `true` のときだけ PostgreSQL の `pg_database_size(current_database())` を実行します

## CLI

```bash
poetry run fast-domain-info
```

Invoke task:

```bash
poetry run invoke info.fast-domain-info
```

CLI は同期版の runtime 情報収集を使います。CLI 表示は API と同じデータ源を使いますが、表示整形は CLI 側で行います。

## 運用メモ

- assets 情報は `config.assets.enable` と upload path 解決結果を元に返します
- DB 情報は repom config の backend 設定を元に返します
- PostgreSQL サイズ取得は既定では無効です
- assets filesystem 集計は process-local cache を使うため、`filesystem_cache_refresh_at` は process 内 cache の更新予定を示します

## 関連テスト

- `tests/integration_tests/test_info_routes.py`
- `tests/integration_tests/test_info_auth_routes.py`
- `tests/unit_tests/test_fast_domain_info.py`

## 関連 guide

- [Config Hook Guide](../config_hook.md)
- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Assets Guide](../assets/README.md)
