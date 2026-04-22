# Proposal #005: mine-py の長時間 invoke task に `arq_job` timeout metadata を適用する

## Metadata

| Item | Value |
|------|---|
| ID | 005 |
| Target package | `mine-py` |
| Type | `migration / contract / guide` |
| Status | `draft` |
| Created | 2026-04-22 |
| Updated | 2026-04-22 |

---

## Summary

fast-domain issue #079 で、API async 実行される invoke task に
on-demand Arq job 用 metadata を設定できるようにした。

mine-py 側では、長時間になり得る `ani-niconico.crawl-detail` などの
`@task(api_enabled=True)` task に `arq_job={"timeout": ..., "max_tries": ...}` を付け、
ARQ の既定 timeout に依存しない運用へ移行してほしい。

---

## Background

mine-py の `ani-niconico.crawl-detail` を API 経由で非同期実行した際、
ARQ worker 側で約 300 秒後に `TimeoutError` が発生した。

mine-py 側では短期対応として default `limit` の縮小と対象選択の修正を行ったが、
fast-domain 側にも on-demand invoke job の timeout 契約が不足していた。

fast-domain 側では以下を実装済み。

- `@task(..., arq_job={"timeout": ..., "max_tries": ...})`
- `register_invoke_task_jobs()` から `registry.job(..., timeout=..., max_tries=...)` への反映
- TaskLog の終端状態ガード
- cancellation / timeout 捕捉時の TaskLog error finalize
- invoke / arq guide への timeout 契約追記

---

## Current state and problem

### Current state

mine-py 側の `ani-niconico.crawl-detail` は API から実行できる invoke task で、
外部サイトアクセスとブラウザ待ちを含むため、実行時間が入力件数・外部サイト状態・asset sync に左右される。

短期対応により default batch は小さくなったが、API async 実行時の timeout は
task 定義上に明示されていない。

### Problem

`arq_job` metadata を設定しない場合、on-demand invoke job は ARQ の既定 timeout / retry に依存する。
長時間 crawler task では、worker ログ上の timeout と TaskLog / DB 進捗の読み取りが難しくなりやすい。

fast-domain 側で終端状態ガードは入ったが、mine-py 側でも task ごとの実行時間見積もりに合う
timeout を明示する必要がある。

---

## Proposed change

### Proposal

mine-py 側で、まず `ani-niconico.crawl-detail` に on-demand job 用 metadata を追加する。

```python
from fast_domain.invoke import task


@task(
    track=True,
    api_enabled=True,
    arq_job={"timeout": 900, "max_tries": 1},
)
def crawl_detail(c, ...):
    ...
```

推奨初期値:

- `timeout=900`
  - default `limit=10` の通常実行に十分な余裕を持たせる
  - 外部サイト遅延や asset sync の揺れを吸収する
- `max_tries=1`
  - crawler task は重複実行・副作用・外部サイト負荷の観点から、ARQ 自動 retry より明示的な再実行を優先する

cron 化する task については、既存どおり `arq_cron` にも timeout を明示する。

```python
@task(
    track=True,
    arq_cron={"hour": 3, "minute": 0, "timeout": 900, "max_tries": 1},
)
def nightly_detail_crawl(c):
    ...
```

### Non-goals

- `ani-niconico.crawl-detail` の batch selection 再設計
- `not_found` 専用 cadence / stale threshold の実装
- crawler を async native に書き換えること
- ARQ timeout による同期関数本体の強制停止

---

## Impact

### Impact on mine-py

必要な対応:

1. fast-domain dependency を issue #079 実装後の版へ更新する
2. `ani-niconico.crawl-detail` に `arq_job={"timeout": 900, "max_tries": 1}` を追加する
3. ほかの API callable な長時間 task も棚卸しし、必要なら同様に `arq_job` を追加する
4. domain guide / issue に、API async 実行時の timeout と推奨 `limit` の関係を記録する
5. ARQ worker を再起動して、更新後の worker settings を反映する

確認観点:

- `POST /tasks/ani-niconico.crawl-detail/run?mode=async` が queued を返す
- worker 起動後、対象 job に `timeout=900` が反映されている
- default `limit=10` 実行が timeout せず完了する
- TaskLog が `queued -> running -> success/error` のいずれかの終端状態へ遷移する
- timeout / cancellation 後に TaskLog が `success` へ戻らない

### Impact on fast-domain

fast-domain 側の実装は issue #079 として完了済み。
mine-py 側対応のために追加の fast-domain 変更は不要。

---

## Migration or rollout notes

1. fast-domain 更新後、mine-py の task 定義に `arq_job` を追加する
2. unit test で decorator metadata が付いていることを確認する
3. API async 実行の integration / manual check を行う
4. worker を再起動する
5. 実行ログと TaskLog を確認し、必要なら `timeout` 値を調整する

既存 DB schema への変更は不要。

---

## Related files

- `fast-domain/src/fast_domain/invoke/decorators.py`
- `fast-domain/src/fast_domain/arq/invoke_bridge.py`
- `fast-domain/src/fast_domain/invoke/manager.py`
- `fast-domain/docs/guides/arq/arq_integration.md`
- `fast-domain/docs/guides/invoke/tracked_task.md`
- `fast-domain/docs/issues/completed/079_invoke_arq_on_demand_timeout_and_tasklog_finalization.md`
- `mine-py/src/domains/ani_niconico/tasks/ani_niconico.py`
- `mine-py/docs/issues/active/116_ani_niconico_crawl_detail_api_arq_timeout.md`
- `mine-py/docs/proposals/004_fast_domain_invoke_arq_timeout_contract.md`

---

## Discussion log

### 2026-04-22

- mine-py proposal #004 を受けて fast-domain issue #079 を実装
- fast-domain 側で on-demand invoke job timeout metadata と TaskLog 終端状態ガードを追加
- mine-py 側では `ani-niconico.crawl-detail` へ `arq_job` metadata を適用する方針

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->

