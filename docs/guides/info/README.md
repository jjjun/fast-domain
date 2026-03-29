# Runtime Info Guide

`fast_domain.info` は、現在の runtime 状態を確認するための feature です。  
主に `/info` API と `fast-domain-info` コマンドから、アプリ設定・DB・assets の状態を確認します。

## 現在の構成

- config: `src/fast_domain/info/config.py`
- API: `src/fast_domain/info/api/routes.py`
- service: `src/fast_domain/info/service.py`
- tasks: `src/fast_domain/info/tasks/`

## 有効化

`info` は現状、デフォルトで有効です。

```python
config.info.enable = True
```

feature declaration により、`config.info.enable = True` のとき `config.info.router_path` が router discovery に追加されます。

## 現在の API

### `GET /info`

現在は admin 限定 endpoint です。

期待値:

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200`

返却内容の中心:

- app
  - `root_path`
  - `data_path`
  - `tasks_enabled`
  - `assets_enabled`
  - `auth_enabled`
  - `arq_enabled`
- database
  - backend
  - target
  - size
  - status
- assets
  - enabled
  - upload root
  - filesystem size
  - logical size
  - active / deleted size
  - type ごとの集計

## CLI

```bash
poetry run fast-domain-info
```

Invoke 経由:

```bash
poetry run invoke info.fast-domain-info
```

## 実装上の注意

- assets 情報は `config.assets.enable` や upload path 解決結果に依存する
- DB 情報は repom config の backend 設定に依存する
- `config.py` の値だけではなく、`CONFIG_HOOK` 適用後の最終設定を見る必要がある

## 関連テスト

- `tests/integration_tests/test_info_routes.py`
- `tests/integration_tests/test_info_auth_routes.py`
- `tests/unit_tests/test_fast_domain_info.py`

## 関連ガイド

- [Config Hook Guide](../config_hook.md)
- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Assets Guide](../assets/README.md)
