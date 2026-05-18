# Proposal #030: mine-py の basekit 移行後 runtime import を修正する

## Metadata

| Item | Value |
|------|---|
| ID | 030 |
| Target package | `mine-py` |
| Type | `bugfix / migration / docs` |
| Status | `proposed` |
| Created | 2026-05-18 |
| Updated | 2026-05-18 |

---

## Summary

mine-py では `basekit` dependency、`basekit.config_hook` 直接利用、`basekit.logging` ベースの `mine_py.logging` wrapper 導入が進んでいる。

一方で、実際に `CONFIG_HOOK=mine_py.config_hook:hook_config` が有効な状態で `mine_py.config` / `mine_py.config_hook` を import すると、`config_hook.py` の top-level import が fast-domain / repom config の再入 import を起こし、`hook_config` 定義前に同じ module を再解決しようとして失敗する。

この proposal は、basekit 移行後の runtime import failure を修正し、logger namespace と資料の整合も含めて mine-py 側を安定させるための作業を整理する。

---

## Background

Proposal #028 では、mine-py の config hook / logging 共通基盤を `basekit` 直接利用へ移行する方針を定義した。

mine-py 側では次の変更が入っている。

- `pyproject.toml` / `uv.lock` に `basekit` を追加
- `src/mine_py/config.py` が `basekit.config_hook` を直接 import
- `src/_/ConfigHook.py` が `basekit.config_hook` の re-export になった
- `src/mine_py/logging.py` が `basekit.logging` を使う project wrapper として追加された
- first-party code の logger import が `mine_py.logging.get_logger` に寄せられた
- `submod/fast-domain` は `ed2f0f6`、その中の `submod/repom` は `199e63c` に更新されている

関連テストは通っているが、runtime import の確認で失敗が見つかった。

---

## Current state and problem

### Passing checks

既存 venv の executable を直接使った範囲では、次の検証は通っている。

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit_tests/test_config_hook_adoption.py tests/unit_tests/test_logging_migration_policy.py
.\.venv\Scripts\ruff.exe check src/_/ConfigHook.py src/mine_py/config.py src/mine_py/logging.py src/_/SlackClient.py src/domains/ani_niconico/services/ani_niconico_asset_ingestion_service.py src/domains/ani_wiki/services/ani_wiki_tv_group_sync_service.py src/domains/ani_yt/services/ani_yt_asset_ingestion_service.py src/domains/zoo_media/api/zoo_media_routes.py src/domains/zoo_media/services/zoo_news_intake_service.py src/domains/zoo_media/services/zoo_news_item_service.py src/domains/zoo_media/tasks/zoo_media.py tests/unit_tests/test_config_hook_adoption.py tests/unit_tests/test_logging_migration_policy.py
```

`uv run` は `.venv\Scripts\server.exe` が実行中で venv 更新に失敗したため、この確認では使えなかった。

### Runtime import failure

`.env` に次の設定がある状態で:

```env
CONFIG_HOOK=mine_py.config_hook:hook_config
```

次の import が失敗する。

```powershell
.\.venv\Scripts\python.exe -c "from mine_py.config import config"
.\.venv\Scripts\python.exe -c "import mine_py.config_hook"
```

失敗の要点:

```text
basekit.config_hook.ConfigHookLoadError:
Config hook function 'hook_config' was not found in module 'mine_py.config_hook'
(CONFIG_HOOK='mine_py.config_hook:hook_config')
```

原因は、`src/mine_py/config_hook.py` の top-level import が重いこと。

```python
from fast_domain.config_hooks.assets import apply_asset_env_overrides
from fast_domain.config_hooks.server import apply_server_env_overrides
from src.mine_py.config_hooks.assets import (
    apply_asset_toml_overrides,
    purge_asset_relations,
    soft_delete_asset_relations,
)
```

この import chain が `fast_domain.assets.cleanup` -> `repom.config` を読み、repom config が同じ `CONFIG_HOOK=mine_py.config_hook:hook_config` を解決しようとする。まだ `mine_py.config_hook` module の import が完了しておらず、`hook_config` が未定義なため hard-fail する。

### Logger namespace issue

`src/mine_py/logging.py` の `_normalize_logger_segment()` は `src.mine_py.config` を `mine_py.config` に正規化しており、`basekit.logging.get_logger(logger_name="mine_py")` と組み合わせると `mine_py.mine_py.config` になる。

期待:

```text
mine_py.config
```

現状:

```text
mine_py.mine_py.config
```

### Documentation issue

次の資料は今回の変更対象だが、文字化けが残っている。

- `docs/guides/development/logging_guide.md`
- `docs/guides/development/README.md`

テストはキーワード存在だけを見ているため通っているが、利用者向け資料としては修正が必要。

### Submodule reproducibility issue

mine-py の `submod/fast-domain` は `ed2f0f6` を指しているが、その中の `submod/repom` が dirty 状態で `856f26b -> 199e63c` に更新されている。

```text
submod/fast-domain:
 M submod/repom
```

このままだと mine-py 側で commit しても、clone 時に同じ repom revision が再現されない。fast-domain 側で repom pointer 更新 commit を作るか、mine-py 側の submodule 運用方針を決める必要がある。

---

## Proposed change

### Proposal

#### 1. `config_hook.py` の top-level import を軽くする

`src/mine_py/config_hook.py` では、fast-domain / asset cleanup / repom config を import する可能性がある処理を top-level から外す。

推奨:

- `apply_asset_env_overrides`
- `apply_server_env_overrides`
- `apply_asset_toml_overrides`
- `purge_asset_relations`
- `soft_delete_asset_relations`

これらは `FastDomainConfig` branch 内で必要になった時点で lazy import する。

また、`src.mine_py...` import は `mine_py...` import に寄せる。

#### 2. runtime import をテストで固定する

次のようなテストを追加する。

```python
def test_mine_py_config_imports_with_project_config_hook(monkeypatch):
    monkeypatch.setenv("CONFIG_HOOK", "mine_py.config_hook:hook_config")
    import importlib

    module = importlib.import_module("mine_py.config")

    assert module.config.package_name == "mine_py"
```

必要に応じて、`mine_py.config_hook` 単体 import も検証する。

#### 3. logger segment 正規化を修正する

`src.mine_py.config` が `config` に正規化されるようにする。

例:

```python
def _normalize_logger_segment(name: str) -> str:
    for prefix in ("src.", "mine_py."):
        name = name.removeprefix(prefix)
    return name or "__init__"
```

または prefix 除去を安定するまで繰り返す。

次の期待値をテストに追加する。

```python
assert _normalize_logger_segment("mine_py.config") == "config"
assert _normalize_logger_segment("src.mine_py.config") == "config"
assert get_logger("src.mine_py.config").name == "mine_py.config"
```

#### 4. docs の文字化けを修正する

次を UTF-8 の日本語文書として再作成する。

- `docs/guides/development/logging_guide.md`
- `docs/guides/development/README.md`

少なくとも、今回の logging 方針が読める状態にする。

#### 5. submodule pointer を再現可能にする

選択肢は 2 つ。

1. fast-domain 側で `submod/repom` pointer を `199e63c` に更新する commit を作る
2. mine-py 側では fast-domain submodule 内の dirty submodule update を戻し、fast-domain の公開済み commit に揃える

basekit config hook 直接利用に repom `199e63c` が必要なら、1 を推奨する。

---

## Non-goals

- mine-py の domain logic は変更しない
- `repom` dependency の削除は扱わない
- `src/_/ConfigHook.py` の互換 re-export 削除はこの proposal では扱わない
- fast-domain assets / invoke / auth の仕様変更はしない

---

## Impact

### Impact on mine-py

- `.env` の `CONFIG_HOOK=mine_py.config_hook:hook_config` が有効な通常 runtime import が安定する
- logger namespace が `mine_py.*` に統一される
- docs が migration 後の方針と一致する
- submodule clone 後の再現性が改善する

### Impact on fast-domain

- fast-domain 側で repom pointer 更新 commit が必要になる可能性がある
- fast-domain 自体の config hook / logging 実装変更は不要

### Impact on repom

- repom 側の追加コード変更は不要
- `199e63c Update config hook documentation for basekit` を使う前提なら submodule pointer の反映が必要

---

## Verification

推奨確認:

```powershell
# server.exe lock が解消している場合
uv run pytest tests/unit_tests/test_config_hook_adoption.py tests/unit_tests/test_logging_migration_policy.py
uv run ruff check src tests

# venv lock が残る場合の代替
.\.venv\Scripts\python.exe -m pytest tests/unit_tests/test_config_hook_adoption.py tests/unit_tests/test_logging_migration_policy.py
.\.venv\Scripts\ruff.exe check src/_/ConfigHook.py src/mine_py/config.py src/mine_py/logging.py tests/unit_tests/test_config_hook_adoption.py tests/unit_tests/test_logging_migration_policy.py

# runtime import
.\.venv\Scripts\python.exe -c "from mine_py.config import config; print(config.package_name)"
.\.venv\Scripts\python.exe -c "import mine_py.config_hook; print(mine_py.config_hook.hook_config)"

# policy search
rg -n "from repom[.]logging import get_logger|import repom[.]logging|repom[.]logging[.]get_logger" src tests -g "!submod/**"
rg -n "from repom\._\.config_hook|import repom\._\.config_hook" src tests -g "!submod/**"
```

Submodule reproducibility:

```powershell
git submodule status --recursive
git -C submod/fast-domain status --short
```

`submod/fast-domain` 内が dirty でないことを確認する。

---

## Related files

- `mine-py/src/mine_py/config_hook.py`
- `mine-py/src/mine_py/config.py`
- `mine-py/src/_/ConfigHook.py`
- `mine-py/src/mine_py/logging.py`
- `mine-py/tests/unit_tests/test_config_hook_adoption.py`
- `mine-py/tests/unit_tests/test_logging_migration_policy.py`
- `mine-py/docs/guides/development/logging_guide.md`
- `mine-py/docs/guides/development/README.md`
- `mine-py/submod/fast-domain`
- `mine-py/submod/fast-domain/submod/repom`

---

## Discussion log

### 2026-05-18

- mine-py 側で basekit 導入済みの変更を確認
- config hook / logging policy tests は通過
- runtime import で `ConfigHookLoadError` を確認
- logger namespace 正規化と docs 文字化けを修正対象に追加
- fast-domain submodule 内の repom pointer dirty 状態を確認

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
