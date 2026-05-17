# Proposal #025: mine-py — ArqConfig の Redis 接続フィールド廃止への追従

## Metadata

| Item | Value |
|------|---|
| ID | 025 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-17 |
| Updated | 2026-05-17 |

---

## Summary

fast-domain で issue #134 を実施し、 `ArqConfig` から
`redis_host` / `redis_port` / `redis_database` の 3 フィールドを廃止した。
今後 arq の Redis 接続情報は `repom.config.config.redis.*` のみが真実となる。

mine-py 側 [`src/mine_py/config_hook.py`](../../../mine-py/src/mine_py/config_hook.py)
は `FastDomainConfig` 分岐の中で `config.arq.redis_port = DEFAULT_REDIS_PORT` を
設定している。 本変更後はこの行が `AttributeError` を起こすため、
mine-py 側で同じく `config.redis.port` のみを設定する形に切り替える必要がある。

---

## Background

fast-domain 側で Redis 接続情報が 2 箇所 (`ArqConfig` と `RepomConfig.redis`)
に書かれており、 config_hook で同じ値を両方に代入する形になっていた
(issue #134 を参照)。 これを `repom.config.redis` 一本化することで二重定義を
解消した。 fast-domain 内部のテストと runtime はすでに切り替え済みで green。

mine-py は workspace 全体で類似の設定パターンを共有しているため、
切り替えが追従されないと CI 起動時に hook 内で例外になる。

---

## Current state and problem

### Current state

mine-py の `hook_config` 関数 (FastDomainConfig 分岐) 抜粋:

```python
# mine-py/src/mine_py/config_hook.py
config.arq.redis_docker_auto_start = True
config.arq.redis_docker_start_timeout = 6
config.arq.redis_port = DEFAULT_REDIS_PORT  # ← issue #134 後は AttributeError
```

`config.redis.container.host_port` / `config.redis.port` の設定は
`RepomConfig` 分岐側に存在しており、 mine-py は実質 2 箇所に同じ値を書いている。

### Problem

- fast-domain の `ArqConfig` から `redis_port` フィールドが消えたため、
  mine-py の `hook_config` を最新の fast-domain と組み合わせると hook 評価時に
  `AttributeError: 'ArqConfig' object has no attribute 'redis_port'` で
  CONFIG_HOOK が失敗する。
- 結果として `uv run server` / `uv run pytest` などの起動経路がすべて落ちる。

---

## Proposed change

### Proposal

mine-py 側の `hook_config` から
`config.arq.redis_port` への代入行を削除する。 接続値は
`config.redis.port` (= `RepomConfig.redis.port`) で完結させる。

差分イメージ:

```diff
 if type(config).__name__ == "FastDomainConfig":
     ...
     config.arq.redis_docker_auto_start = True
     config.arq.redis_docker_start_timeout = 6
-    config.arq.redis_port = DEFAULT_REDIS_PORT
+    # Redis 接続値は RepomConfig 分岐の config.redis.port で設定済み (issue #134)
     ...
```

同時に、 `RepomConfig` 分岐側で `config.redis.port = DEFAULT_REDIS_PORT` が
正しく設定されているか確認する (現状はすでに設定済み)。

### Non-goals

- `DEFAULT_REDIS_PORT` 定数の置き場所変更は今回行わない (mine-py 内に残してよい)。
- `_/ConfigHook.py` の Config 基底クラス統合 (issue #137) はスコープ外。

---

## Impact

### Impact on mine-py

- `src/mine_py/config_hook.py` 1 ファイルの 1 行を削除するのみ。
- 動作上の差分なし (同じ値が `config.redis.port` から取れる)。

### Impact on fast-domain

なし。 本変更を mine-py 側で追従しないと、 mine-py での fast-domain 利用が
起動できなくなる。

---

## Migration or rollout notes

mine-py 側の追従は fast-domain の更新と同期して行う必要がある。

1. fast-domain main に issue #134 のコミットが入ったタイミングを基準にする
2. mine-py 側でブランチを切り、 `config.arq.redis_port` の代入を削除
3. `uv run server` で起動確認 (実際に `repom_config.redis.port == DEFAULT_REDIS_PORT` であることを `/info` または `repom_info` で目視確認)
4. `uv run pytest` を実行して mine-py 側テストも green を確認

---

## Related files

- fast-domain: [src/fast_domain/arq/config.py](../../src/fast_domain/arq/config.py)
- fast-domain: [src/fast_domain/arq/dependencies.py](../../src/fast_domain/arq/dependencies.py)
- fast-domain: [src/fast_domain/arq/worker_builder.py](../../src/fast_domain/arq/worker_builder.py)
- fast-domain: [src/fast_domain/info/cli.py](../../src/fast_domain/info/cli.py)
- fast-domain: [src/fast_domain/config_hook.py](../../src/fast_domain/config_hook.py)
- fast-domain issue: [docs/issues/completed/134_unify_arq_redis_settings_with_repom_redis_config.md](../issues/completed/134_unify_arq_redis_settings_with_repom_redis_config.md)
- mine-py: `src/mine_py/config_hook.py` (要修正)

---

## Discussion log

### 2026-05-17

- fast-domain issue #134 を実施。 `ArqConfig` から `redis_host` / `redis_port` / `redis_database` を削除し、 参照箇所をすべて `repom.config.redis.*` に切替済み。
- mine-py 側の追従が必要な箇所は `src/mine_py/config_hook.py` の 1 行のみ。
- proposal として共有し、 mine-py 側のメンテで取り込む。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
