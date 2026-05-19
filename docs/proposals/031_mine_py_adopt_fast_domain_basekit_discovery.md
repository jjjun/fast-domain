# Proposal #031: mine-py adopt fast-domain basekit discovery update

## Metadata

| Item | Value |
|------|---|
| ID | 031 |
| Target package | `mine-py` |
| Type | `migration / dependency / docs / verification` |
| Status | `proposed` |
| Created | 2026-05-19 |
| Updated | 2026-05-19 |

---

## Summary

fast-domain は router / task / model discovery で `repom._.discovery` を使わず、`basekit.discovery` を直接使うようになった。
mine-py は fast-domain を editable submodule として利用しているため、fast-domain submodule と root dependency の `basekit` revision を揃え、project-side の registration 設定が新しい discovery 経路で読み込めることを確認する必要がある。

mine-py の `src/` / `tests/` には `repom._.discovery` への直接参照は見つからなかったため、主な修正は依存更新、submodule 更新、docs / agent instruction の参照先更新、回帰確認である。

---

## Background

fast-domain 側では次の変更が入った。

- `src/fast_domain/config.py` が `basekit.discovery.normalize_paths` を import する
- `src/fast_domain/routes.py` が `basekit.discovery.import_from_packages` を import する
- `src/fast_domain/invoke/config.py` と `src/fast_domain/invoke/loader.py` が `basekit.discovery` を使う
- `pyproject.toml` / `uv.lock` の `basekit` revision が `ccdf6f3fbcfee5e0b93b27e294ea6507af408dc2` へ更新された
- docs / AGENTS は config hook、discovery、logging の一次情報を basekit に整理した

mine-py 側の現状確認:

- `submod/fast-domain` は `42e314a update repom` を指している
- workspace の fast-domain 最新は `da58108 Resolve import sort baseline and update basekit docs`
- mine-py root の `pyproject.toml` は `basekit` を `ca97f2dba52120fa28c543678830d69b9ee608d9` に pin している
- `src/mine_py/config_hook.py` は `FastDomainConfig` に `router_paths`, `tasks.task_packages`, `arq.definition_packages`, `model_locations` を渡している
- `src/mine_py/config_hooks/model.py` は `allowed_package_prefixes` に `src.`, `repom.`, `fast_domain.` を追加している
- `src/` / `tests/` には `repom._.discovery`、`basekit.discovery`、`import_from_packages` の project-side 直接参照は見つからなかった

---

## Current state and problem

### Current state

mine-py はすでに Proposal #028 / #030 の流れで、config hook と logging は basekit 直接利用へ移行済みである。

```python
# src/mine_py/config.py
from basekit.config_hook import Config, get_config_from_hook
```

```python
# src/mine_py/logging.py
from basekit.logging import get_logger as get_basekit_logger
```

一方で、fast-domain の discovery 更新は mine-py 側にはまだ取り込まれていない。

```toml
# mine-py/pyproject.toml
basekit = { git = "https://github.com/jjjun/basekit.git", rev = "ca97f2dba52120fa28c543678830d69b9ee608d9" }
fast-domain = { path = "./submod/fast-domain", editable = true }
```

### Problem

1. mine-py root と fast-domain submodule が違う `basekit` revision を要求する状態になる。
2. fast-domain submodule を新しくしても、mine-py root の `uv.lock` が古い `basekit` revision を固定していると再現性が崩れる。
3. mine-py docs / AGENTS / CLAUDE には、削除済みまたは現行一次情報ではない `submod/fast-domain/submod/repom/docs/guides/features/config_hook_guide.md` への参照が残っている。
4. `router_paths` / `task_packages` / `model_locations` は mine-py 側が大量に注入しているため、`basekit.discovery` 経由でも startup、task discovery、model import が問題なく動くことを確認する必要がある。

---

## Proposed change

### Proposal

#### 1. fast-domain submodule を更新する

mine-py の `submod/fast-domain` を、少なくとも次の fast-domain commit を含む revision へ更新する。

- `d826e77 Adopt basekit discovery utilities`
- `eef1479 docs(issues): move #149 to completed (basekit migration done)`
- `da58108 Resolve import sort baseline and update basekit docs`

#### 2. mine-py root の `basekit` pin を fast-domain と揃える

`pyproject.toml` と `uv.lock` の `basekit` revision を fast-domain 側と同じ revision に更新する。

```toml
[tool.uv.sources]
basekit = { git = "https://github.com/jjjun/basekit.git", rev = "ccdf6f3fbcfee5e0b93b27e294ea6507af408dc2" }
```

その後、lock を再生成する。

```powershell
uv lock
```

#### 3. docs / agent instructions の古い repom guide 参照を置換する

mine-py 側の現行入口資料では、config hook / discovery / logging の一次情報を basekit と fast-domain guide に寄せる。

置換対象候補:

- `AGENTS.md`
- `CLAUDE.md`
- `docs/README.md`
- `docs/guides/development/repom_guide.md`
- `docs/guides/development/logging_guide.md`

置換方針:

- `basekit.config_hook`
- `basekit.discovery`
- `basekit.logging`
- `submod/fast-domain/docs/guides/config_hook.md`
- `submod/fast-domain/docs/guides/logging_guide.md`
- `submod/fast-domain/docs/guides/invoke/loader.md`
- `submod/fast-domain/docs/guides/invoke/configuration.md`

`submod/fast-domain/submod/repom/docs/...` は repository / ORM / testing の補助資料として残し、config hook / discovery / logging の一次情報にはしない。

#### 4. discovery 経由の project registration を回帰確認する

mine-py 側は fast-domain config hook に次を注入しているため、新しい `basekit.discovery` 経路で同じ結果になることを確認する。

- `config.router_paths = ROUTER_PATHS`
- `config.tasks.task_packages = list(TASK_PACKAGES)`
- `config.arq.definition_packages = list(ARQ_DEFINITION_PACKAGES)`
- `apply_model_settings(config)` による `model_locations` / `allowed_package_prefixes` / `model_excluded_dirs`

必要に応じて、既存の config hook adoption test に次を追加する。

```python
def test_fast_domain_config_uses_mine_py_registration_lists():
    from fast_domain.config import config

    assert "src.domains.ani_video.api" in config.get_router_paths()
    assert "src.domains.ani_video.tasks" in config.get_task_packages()
    assert "src.domains.ani_video.models" in config.get_model_locations()
```

#### 5. policy search を追加または更新する

mine-py first-party code では引き続き `repom._.discovery` を直接使わない方針にする。

```powershell
rg -n "repom\._\.discovery|from repom\._\.discovery|import repom\._\.discovery" src tests -g "!submod/**"
```

docs については historical proposal / completed issue を除外して確認する。

```powershell
rg -n "submod/fast-domain/submod/repom/docs/guides/features/(config_hook|logging)_guide|repom discovery" AGENTS.md CLAUDE.md docs -g "*.md" -g "!docs/proposals/**" -g "!docs/issues/completed/**"
```

### Non-goals

- mine-py domain logic の変更
- `repom` dependency の削除
- fast-domain の追加 API 変更
- historical proposal / completed issue の全書き換え

---

## Impact

### Impact on mine-py

- fast-domain submodule と basekit dependency が同じ discovery 実装を前提に揃う
- router / task / model registration は従来通り mine-py の `config_hook.py` が担当する
- docs / agent instructions から古い repom feature guide 参照が減り、判断基準が basekit / fast-domain guide に揃う
- `uv run invoke --list`、`uv run invoke fast-domain.info`、startup 時の import failure を早期検出できる

### Impact on fast-domain

- fast-domain 側の追加実装は不要
- mine-py が `basekit.discovery` 採用済み fast-domain revision を取り込むことで、`repom._.discovery` 削除後の downstream compatibility を確認できる

### Impact on repom

- repom 側の追加実装は不要
- mine-py は repository / ORM / testing では引き続き repom を利用する
- config hook / discovery / logging の一次情報として repom feature guide を参照しない

---

## Migration or rollout notes

推奨順序:

1. mine-py の `submod/fast-domain` を `da58108` 以降へ更新する
2. `pyproject.toml` の `basekit` revision を `ccdf6f3fbcfee5e0b93b27e294ea6507af408dc2` へ更新する
3. `uv lock` を実行して `uv.lock` を更新する
4. docs / AGENTS / CLAUDE の古い repom feature guide 参照を basekit / fast-domain guide へ置換する
5. config hook / discovery / logging policy tests を更新する
6. startup / task / model discovery の回帰確認を実行する

推奨確認:

```powershell
uv run pytest tests/unit_tests/test_config_hook_adoption.py tests/unit_tests/test_logging_migration_policy.py
uv run ruff check src tests
uv run invoke --list
uv run invoke fast-domain.info
uv run python -c "from fast_domain.config import config; print(config.get_task_packages()); print(config.get_model_locations())"
```

assets / YouTube / video verification 周辺の fast-domain 更新を同時に取り込む場合は、mine-py の実 server に対する runtime E2E も対象に含める。

```powershell
uv run python -m fast_domain.scripts.video_asset_verification_e2e --base-url http://localhost:<mine-py-port> --cases all
uv run python -m fast_domain.scripts.youtube_asset_download_e2e --base-url http://localhost:<mine-py-port>
```

---

## Related files

fast-domain:

- `src/fast_domain/config.py`
- `src/fast_domain/routes.py`
- `src/fast_domain/invoke/config.py`
- `src/fast_domain/invoke/loader.py`
- `docs/guides/config_hook.md`
- `docs/guides/invoke/loader.md`
- `docs/guides/invoke/configuration.md`
- `docs/guides/logging_guide.md`
- `docs/issues/completed/152_adopt_basekit_discovery_utilities.md`

mine-py:

- `pyproject.toml`
- `uv.lock`
- `submod/fast-domain`
- `AGENTS.md`
- `CLAUDE.md`
- `docs/README.md`
- `docs/guides/development/repom_guide.md`
- `docs/guides/development/logging_guide.md`
- `src/mine_py/config_hook.py`
- `src/mine_py/config_hooks/domains.py`
- `src/mine_py/config_hooks/model.py`
- `tests/unit_tests/test_config_hook_adoption.py`
- `tests/unit_tests/test_logging_migration_policy.py`

---

## Discussion log

### 2026-05-19

- mine-py `src` / `tests` には `repom._.discovery` の直接参照がないことを確認した。
- mine-py root の `basekit` pin は fast-domain 最新より古い `ca97f2d...` のままであることを確認した。
- mine-py `submod/fast-domain` は `42e314a`、workspace fast-domain は `da58108` で差分があることを確認した。
- mine-py docs / AGENTS / CLAUDE に repom feature guide 参照が残っていることを確認した。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
