# Proposal #021: mine-py — fast-domain config_hooks helper の活用

## Metadata

| Item | Value |
|------|---|
| ID | 021 |
| Target package | `mine-py` |
| Type | `design / migration` |
| Status | `draft` |
| Created | 2026-05-10 |
| Updated | 2026-05-10 |

---

## Summary

fast-domain の `config_hook.py` に混在していた apply 関数群を
`src/fast_domain/config_hooks/` 配下に領域別ファイルとして切り出した。

mine-py は fast-domain を dependency として持つため、これらの helper を
直接 import して活用できる。
mine-py 側で同等の処理を再実装している箇所があれば、fast-domain の helper に置き換えることで
重複を排除し、変更追従の負担を減らせる。

---

## Background

fast-domain では次の変更を実施した（2026-05-09〜10）。

- `src/fast_domain/config_hooks/auth.py` — `apply_auth_rs256_config`
- `src/fast_domain/config_hooks/assets.py` — `apply_asset_env_overrides`
- `src/fast_domain/config_hooks/model.py` — `apply_model_settings`
- `src/fast_domain/config_hooks/server.py` — `apply_server_env_overrides`

mine-py 側ではすでに `src/mine_py/config_hooks/` を暫定導入済み（proposal #036 参照）。
今回の fast-domain 側変更により、mine-py が自前で持つ必要のない処理と
fast-domain から直接 import できる処理が明確になった。

---

## Current state and problem

### fast-domain 側（変更後）

| ファイル | 関数 | 概要 |
|---|---|---|
| `config_hooks/auth.py` | `apply_auth_rs256_config` | fast-domain 開発環境用 RS256 鍵設定 |
| `config_hooks/assets.py` | `apply_asset_env_overrides` | `FAST_DOMAIN_YOUTUBE_API_KEY` / `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` を env から上書き |
| `config_hooks/model.py` | `apply_model_settings` | `model_locations` / `allowed_package_prefixes` / `model_excluded_dirs` を設定 |
| `config_hooks/server.py` | `apply_server_env_overrides` | `FAST_DOMAIN_SERVER_PORT` を env から上書き |

### mine-py 側（現状）

proposal #036 で導入した `src/mine_py/config_hooks/` には:

- `auth.py` — `apply_auth_rs256_config`（mine-py 固有の鍵 ID / issuer / audience）、`apply_auth_login_rate_limit_config`
- `assets.py` — `soft_delete_asset_relations`、`purge_asset_relations`

### 問題

- `apply_server_env_overrides` は mine-py 側に存在しないが、CI/CD や e2e スクリプトでポートを
  env で切り替えたい場面は mine-py でも発生しうる
- `apply_asset_env_overrides`（YouTube API キー・purge 保持期間の env 上書き）は
  mine-py 側で再実装しているか、`hook_config()` に直書きしている可能性がある
- `apply_model_settings` の呼び出しが mine-py の `hook_config()` に正しく含まれているか確認が必要

---

## Proposed change

### 提案 1: `apply_server_env_overrides` を fast-domain から import する

mine-py の `hook_config()` または `config_hooks/` の適切な helper から呼び出す。

```python
# src/mine_py/config_hook.py
from fast_domain.config_hooks.server import apply_server_env_overrides

def hook_config(config):
    ...
    apply_server_env_overrides(config)
    return config
```

これにより `FAST_DOMAIN_SERVER_PORT` で mine-py サーバのポートも env から切り替えられる。

### 提案 2: `apply_asset_env_overrides` を fast-domain から import する

mine-py で YouTube API キーや purge 保持期間を env で上書きしたい場合、
再実装せず fast-domain の helper を直接使う。

```python
from fast_domain.config_hooks.assets import apply_asset_env_overrides

def hook_config(config):
    ...
    apply_asset_env_overrides(config)
    return config
```

### 提案 3: `apply_model_settings` の呼び出しを確認・統一する

mine-py の `hook_config()` で `apply_model_settings` が正しく呼ばれているか確認し、
不足があれば追加する。

```python
from fast_domain.config_hooks.model import apply_model_settings

def hook_config(config):
    ...
    apply_model_settings(config)
    return config
```

### 提案 4: mine-py の `config_hook_structure_guide.md` を fast-domain docs へ参照させる

fast-domain の `docs/guides/config_hook.md` に `config_hooks/` のガイドが追加された。
mine-py の暫定ガイド（`docs/guides/development/config_hook_structure_guide.md`）は
fast-domain docs への参照リンクを追加し、重複している説明を削減する。

### Non-goals

- mine-py 固有の `apply_auth_rs256_config`（鍵 ID / issuer / audience が異なる）は置き換えない
- mine-py 固有の `soft_delete_asset_relations` / `purge_asset_relations` は置き換えない
- `apply_auth_login_rate_limit_config` は fast-domain 側にないため変更なし

---

## Impact

### Impact on mine-py

- `config_hook.py` に `from fast_domain.config_hooks.server import apply_server_env_overrides` を追加
- `config_hook.py` に `from fast_domain.config_hooks.assets import apply_asset_env_overrides` を追加（既存の inline 処理と重複がなければ置き換え）
- `apply_model_settings` の呼び出し有無を確認し、不足があれば追加
- `config_hook_structure_guide.md` に fast-domain docs へのリンクを追加

### Impact on fast-domain

なし。`config_hooks/` の各 helper は mine-py からの import を想定した public API として設計済み。

---

## Migration or rollout notes

- 各 helper は import するだけで動作する。破壊的変更なし
- `apply_server_env_overrides` / `apply_asset_env_overrides` は env 変数がなければ何もしないため、
  既存の動作への影響は最小限
- 変更後の検証: `poetry run pytest tests/unit_tests/` を mine-py 側で実行して確認する

---

## 関連資料

- `src/fast_domain/config_hooks/server.py`
- `src/fast_domain/config_hooks/assets.py`
- `src/fast_domain/config_hooks/model.py`
- `docs/guides/config_hook.md` — 「fast-domain Runtime Environment Overrides」および「fast-domain 組み込み apply helper」セクション
- `docs/proposals/README.md`
- proposal #036（mine-py config_hook helper layout guide）
