# Proposal #034: repom — config_hooks ディレクトリと env apply helper の導入

## Metadata

| Item | Value |
|------|---|
| ID | 034 |
| Target package | `repom` |
| Type | `design / migration` |
| Status | `draft` |
| Created | 2026-05-20 |
| Updated | 2026-05-20 |

---

## Summary

repom の `RepomConfig` には、env から直接値を読み取るプロパティが残っている
（代表例: `redis_port` プロパティが `REDIS_PORT` を読む）。
これは「config dataclass は env を触らない」という fast-domain の設計方針と一致せず、
さらに `config.redis.port` (`RedisConfig` field) と二重の経路が存在し、
値が食い違いうる潜在バグになっている。

本 proposal では、repom 側に **`repom/config_hooks/` ディレクトリ** を新設し、
env からの override を apply helper として切り出すことを提案する。
fast-domain は既に同じパターンを `src/fast_domain/config_hooks/` で運用しており
（`apply_asset_env_overrides` / `apply_auth_rs256_config` など）、
repom 起源の設定（Redis / Postgres など）の env override も repom 側で
所有することで責務分割が綺麗になる。

具体的には、まず `apply_redis_env_overrides(config)` を導入し、
`RepomConfig.redis_port` プロパティの env 読み込みを廃止する。
今後 Postgres / SQLAlchemy echo 等の env override が必要になっても、
同じ `config_hooks/` 配下に追加できる拡張ポイントとして仕様化する。

---

## Background

fast-domain では config_hook の設計上、

- `config.py` (dataclass) は **env を一切触らない**
- env / TOML / その他外部ソースからの override は `config_hooks/` 配下の
  `apply_*` helper に集約し、`hook_config()` から呼び出し順序を明示する

というポリシーを `docs/guides/config_hook.md` に明文化済みである
（fast-domain 側ガイド: [docs/guides/config_hook.md](../guides/config_hook.md)）。
実装例は `src/fast_domain/config_hooks/assets.py` の
`apply_asset_env_overrides()` を参照。

一方 repom の `submod/repom/repom/config.py` には、
`@property` の中で `os.getenv` を呼ぶコードが残っている。

```python
# submod/repom/repom/config.py:162-176
@property
def redis_port(self) -> int:
    """Redis ポート番号（デフォルト: 6379）

    環境変数 REDIS_PORT で上書き可能
    """
    from os import getenv
    return int(getenv('REDIS_PORT', '6379'))
```

fast-domain や mine-py は repom を依存先として利用するため、
repom 側に env override の責務が残っていると、

- fast-domain の `hook_config()` で `config.redis.port = 6381` をセットしても、
  `config.redis_port` (property) は env と固定 default しか見ないため別値を返す
- env 名・バリデーション・ドキュメント所有権が repom と downstream に分散する
- mine-py や他 downstream が同じ env を扱うとき再実装を強いられる

という不整合と重複が起きている。
これは repom 側でしか直せないため、issue ではなく proposal として整理する。

---

## Current state and problem

### Current state

#### repom 側

- `RepomConfig.redis_port` プロパティ（`submod/repom/repom/config.py:162-176`）
  が `REDIS_PORT` を直接読む
- `RedisConfig.port` (`submod/repom/repom/redis/config.py:30`) は dataclass field
  でデフォルト 6379
- repom の Redis 関連の実利用箇所（`repom/redis/manage.py`,
  `repom/scripts/repom_info.py` 等）は **すべて `config.redis.port` 側** を参照しており、
  `RepomConfig.redis_port` プロパティを参照しているコードは
  fast-domain 配下にも repom 配下にも存在しない（2026-05-20 時点の grep 結果）
- repom 側ドキュメント `submod/repom/docs/guides/redis/README.md`,
  `submod/repom/docs/guides/redis/redis_manager_guide.md` では
  `REDIS_PORT` 環境変数の利用が案内されている

#### fast-domain 側

- `src/fast_domain/config_hook.py` で
  `config.redis.port = 6381` をハードコード設定している
- env override 用 helper はすでに 4 ファイル運用中:
  - `config_hooks/auth.py` — `apply_auth_rs256_config`
  - `config_hooks/assets.py` — `apply_asset_env_overrides`
  - `config_hooks/server.py` — `apply_server_env_overrides`
  - `config_hooks/model.py` — `apply_model_settings`
- `docs/guides/config_hook.md` に env override の推奨パターンと配置ルールが文書化済み

### Problem

1. **二重経路と食い違い**
   `RepomConfig.redis_port` (property) と `config.redis.port` (field) が独立しており、
   downstream が field を書き換えても property は env / 固定 default しか返さない。
   現状は property が無参照のため実害がないが、潜在バグとして残る。

2. **責務の分散**
   Redis 設定の所有権は repom（`RedisConfig`）にあるのに、env override の実装が
   downstream 側に分散する形になりがち。
   fast-domain で `FAST_DOMAIN_REDIS_PORT` 的な env を新設すると、
   repom の `REDIS_PORT` と二系統の env が並ぶことになり混乱の元になる。

3. **拡張ポイント不在**
   今後 Postgres / SQLAlchemy echo / Redis password など、
   repom 起源の設定で env override を増やしたくなったとき、
   配置場所のルールが repom 側に存在しないため場当たり対応になる。

4. **fast-domain ポリシーとの非対称**
   fast-domain は config dataclass を env-free に保つ規約を採用済みだが、
   repom の `redis_port` プロパティが env を読むことでこの規約が
   依存ツリー全体としては成立していない。

---

## Proposed change

### Proposal

#### 1. `repom/config_hooks/` ディレクトリの新設

fast-domain と同じ層構造を repom に導入する。

```text
submod/repom/repom/
├── config.py
├── config_hook.py
└── config_hooks/              # 新規
    ├── __init__.py            # 空（再エクスポートは置かない）
    └── redis.py               # apply_redis_env_overrides
```

仕様（fast-domain の `docs/guides/config_hook.md` の方針に揃える）:

- `config_hooks/` 配下の helper は **`apply_<area>_<source>_overrides(config)` 命名**を推奨
  （例: `apply_redis_env_overrides`, `apply_postgres_env_overrides`）
- helper は **`config.py` / `config_hook.py` を import しない**（循環防止）
- `__init__.py` は空のまま。再エクスポートは置かない
- 各 helper は **単独で unit test 可能**な純関数とする（副作用は config への代入のみ）
- env / TOML / その他外部ソースは **別ファイルに分離**することを推奨
  （例: env 由来は `redis.py`、TOML 由来は `redis_toml.py`）
- 例外は `ValueError` を投げる。型変換失敗時は `from exc` で原因を保持する

#### 2. `apply_redis_env_overrides` の実装

```python
# submod/repom/repom/config_hooks/redis.py
import os
from dataclasses import dataclass


def apply_redis_env_overrides(config: dataclass) -> None:
    """Apply Redis runtime overrides from environment variables.

    Reads REDIS_PORT and assigns to config.redis.port.
    """
    if not hasattr(config, "redis"):
        return

    raw_port = os.getenv("REDIS_PORT")
    if raw_port is None:
        return

    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("REDIS_PORT must be an integer") from exc
    if not (0 < port < 65536):
        raise ValueError("REDIS_PORT must be between 1 and 65535")

    config.redis.port = port
```

env 名は **既存 repom ドキュメント** との互換性を優先し `REDIS_PORT` のまま採用する。

#### 3. `RepomConfig.redis_port` プロパティの整理

二重経路を解消するため、現在の env 読み込み実装を変更する。
選択肢は 2 つあり、repom 側の判断に委ねる:

- **(a) プロパティを削除する**
  - 参照箇所がないため安全（fast-domain / repom 配下を grep 済み）
  - repom standalone で `config.redis_port` を直接読んでいる外部利用者がいた場合のみ breaking
- **(b) プロパティを `return self.redis.port` に書き換える**
  - 後方互換を保ちつつ、二経路を実質一本化できる
  - env 読みは `apply_redis_env_overrides` 側に一本化される

fast-domain 側からの推奨は **(b)**。実害がない範囲で互換を残し、
env 読みの責務だけを apply helper に移すのが最小変更。

#### 4. repom standalone での env 自動適用方針

repom を standalone（CONFIG_HOOK 未設定）で利用したとき、
`REDIS_PORT` 環境変数が従来通り適用されることを保ちたい場合は、
repom 側で以下のいずれかを採用する。これも repom 側の判断:

- **(i) repom の `config.py` 末尾で helper を 1 行呼ぶ**
  - `config = get_config_from_hook(config)` の前後で
    `apply_redis_env_overrides(config)` を呼ぶ
  - standalone でも env が効く挙動が維持される
- **(ii) CONFIG_HOOK を必須運用にする**
  - repom の README / guide で「env override は hook 経由で `apply_*` を呼ぶ」と明記
  - standalone ユーザは自分の hook で helper を呼ぶ責務

fast-domain 側は CONFIG_HOOK で hook を持っているため、どちらでも問題ない。
ただし既存 repom ドキュメント（`docs/guides/redis/README.md`）の
「`REDIS_PORT=6380 uv run redis_start` で port を変えられる」という案内を
維持するなら **(i)** が一貫する。

#### 5. ドキュメント更新

repom 側で次のドキュメントを更新する:

- `submod/repom/docs/guides/redis/README.md` / `redis_manager_guide.md`:
  `REDIS_PORT` の処理経路を「`apply_redis_env_overrides` 経由」と明記
- 新規 guide（任意）: `submod/repom/docs/guides/config/config_hooks_guide.md` 等で
  `config_hooks/` ディレクトリの仕様（命名 / 配置 / 順序）を明文化

### Non-goals

- **Postgres / SQLAlchemy echo 等、他の env override への拡張**
  本 proposal では `apply_redis_env_overrides` のみ提供する。
  Postgres などの env 化は別途必要になったタイミングで個別判断。
  本 proposal はそのための「配置場所と命名規約」だけを先に整える。
- **basekit への helper 移設**
  汎用化は将来 basekit に切り出す余地があるが、現時点では repom 側に閉じる。
- **fast-domain 側で `FAST_DOMAIN_REDIS_PORT` を新設する案**
  Redis 設定の所有権は repom 側にあるため採用しない（議論のうえ却下）。

---

## Impact

### Impact on repom

必要な変更:

- [ ] `repom/config_hooks/__init__.py` を新規作成（空ファイル）
- [ ] `repom/config_hooks/redis.py` を新規作成し `apply_redis_env_overrides` を実装
- [ ] `repom/config.py:162-176` の `redis_port` プロパティを
      `return self.redis.port` に書き換え（推奨案 (b)）
- [ ] standalone で env 自動適用を維持するなら、`repom/config.py` 末尾、
      `get_config_from_hook` 前後で `apply_redis_env_overrides(config)` を呼ぶ
- [ ] `repom/config_hook.py:47` の `config.redis.port = 6380` 設定例の前後で
      apply helper を呼ぶ形に整理（example として）
- [ ] `tests/unit_tests/` に `apply_redis_env_overrides` の単体テストを追加
  - `REDIS_PORT` 未設定 → 何もしない
  - `REDIS_PORT=6381` → `config.redis.port == 6381`
  - `REDIS_PORT=invalid` → `ValueError`
  - `REDIS_PORT=0` / `REDIS_PORT=70000` → `ValueError`
  - `config.redis` が存在しない config が来ても落ちない
- [ ] `docs/guides/redis/README.md` / `redis_manager_guide.md` の `REDIS_PORT` 案内を更新
- [ ] （任意）`docs/guides/config/config_hooks_guide.md` を新設し、
      `config_hooks/` ディレクトリ仕様（命名 / 配置 / 順序）を明文化

互換性:

- 動作互換: `REDIS_PORT` env による override は **挙動を維持**
- API 互換: `RepomConfig.redis_port` プロパティは残す（(b) 採用時）。
  ただし戻り値が「env 値 or 6379」から「`self.redis.port`」に変わるため、
  hook で `config.redis.port` を書き換えた後の挙動は **より直感的になる**
  （これまで食い違っていたものが揃う方向の変更）

### Impact on fast-domain

必要な変更:

- [ ] `src/fast_domain/config_hook.py` の import 追加:
      `from repom.config_hooks.redis import apply_redis_env_overrides`
- [ ] `hook_config()` の末尾、`apply_*` の並びに
      `apply_redis_env_overrides(config)` を追加
      （`config.redis.port = 6381` のハードコード後に呼ぶこと）
- [ ] `docs/guides/config_hook.md` の env override テーブルに
      `REDIS_PORT → config.redis.port` を追記

不要な変更:

- fast-domain 側に Redis 用 env helper を新設する必要はない
- `FAST_DOMAIN_REDIS_PORT` 系の env 名導入は不要

---

## Migration or rollout notes

### 推奨実行順序

1. **repom 側で `repom/config_hooks/` ディレクトリと `apply_redis_env_overrides` を導入**
2. **repom 側で `RepomConfig.redis_port` プロパティを整理**（推奨案 (b)）
3. **repom 側で unit test を追加し、既存テストが通ることを確認**
4. **fast-domain 側で `submod/repom` を更新後の repom commit に上げ、
   `config_hook.py` で helper を呼ぶ**
5. **fast-domain 側で `uv run pytest tests/unit_tests/test_arq_config_integration.py`
   等の Redis 関連テストを実行**

並行運用や fallback は不要。`apply_redis_env_overrides` 導入と
`redis_port` プロパティ整理は同一 PR で実施しても問題ない（参照箇所がないため）。

### 検証コマンド（repom 側）

```bash
uv run pytest tests/unit_tests
uv run pytest tests/behavior_tests
```

### 検証コマンド（fast-domain 側、repom 更新後）

```bash
uv run pytest tests/unit_tests/test_arq_config_integration.py
uv run pytest tests/unit_tests/arq/
uv run pytest tests/integration_tests/test_arq_integration.py
uv run ruff check src tests
```

env override 手動確認:

```bash
REDIS_PORT=6390 uv run python -c "from repom.config import config; print(config.redis.port)"
# => 6390
```

---

## Related files

### fast-domain 側

- `src/fast_domain/config.py`
- `src/fast_domain/config_hook.py`
- `src/fast_domain/config_hooks/__init__.py`
- `src/fast_domain/config_hooks/assets.py`（実装パターンの参考）
- `src/fast_domain/config_hooks/auth.py`
- `src/fast_domain/config_hooks/server.py`
- `src/fast_domain/config_hooks/model.py`
- `docs/guides/config_hook.md`（fast-domain 側の config_hooks 仕様）

### repom 側

- `submod/repom/repom/config.py`（`redis_port` プロパティの所在）
- `submod/repom/repom/config_hook.py`（example hook、helper 呼び出し追加先）
- `submod/repom/repom/redis/config.py`（`RedisConfig` field 定義）
- `submod/repom/repom/redis/manage.py`（`config.redis.port` 利用箇所）
- `submod/repom/repom/scripts/repom_info.py`（`config.redis.port` 利用箇所）
- `submod/repom/docs/guides/redis/README.md`
- `submod/repom/docs/guides/redis/redis_manager_guide.md`

### 参考: 過去の関連 proposal

- `docs/proposals/025_mine_py_arq_redis_settings_via_repom_config.md`
  （`config.redis.port` への一本化、`ArqConfig.redis_port` 廃止の経緯）
- `docs/proposals/021_mine_py_adopt_config_hooks_helpers.md`
  （downstream で `config_hooks/` helper を採用するパターンの先例）
- `docs/proposals/022_repom_remove_unused_imports_in_config_hook.md`
  （repom の `config_hook.py` 整理の先例）

---

## Discussion log

### 2026-05-20 — fast-domain

- fast-domain の `redis_port` 設計を整理する中で、repom 側 property の
  env 読み込みが二重経路の原因になっていることが判明
- 初期案では fast-domain 側に `apply_redis_env_overrides` を置く方向だったが、
  Redis 設定の所有権は repom 側（`RedisConfig`）にあるため、
  helper も repom 側で持つ方が責務が綺麗、という結論で proposal 化
- env 名は repom 既存ドキュメントの `REDIS_PORT` を維持する方針で合意
- `config_hooks/` ディレクトリの仕様は fast-domain 側
  `docs/guides/config_hook.md` の規約をそのまま流用する形を推奨

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
