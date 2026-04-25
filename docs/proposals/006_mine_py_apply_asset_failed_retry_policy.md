# Proposal #006: mine-py に asset failed retry policy を適用する

## Metadata

| Item | Value |
|------|---|
| ID | 006 |
| Target package | `mine-py` |
| Type | `migration / contract / guide` |
| Status | `draft` |
| Created | 2026-04-25 |
| Updated | 2026-04-25 |

---

## Summary

fast-domain issue #093 で、assets の failed 系 task に共通の retry policy を追加した。

対象 task は `assets.verify-failed`, `assets.link.check-sites-failed`, `assets.link.sync-screenshots-failed`, `assets.youtube.sync-thumbnails-failed` である。mine-py 側では fast-domain の更新に合わせて DB migration を適用し、cron / worker の運用設定と task 実行手順を更新する必要がある。

この proposal では、mine-py で必要になる DB schema 変更、依存更新、運用確認、必要に応じた設定調整を整理する。

---

## Background

mine-py は fast-domain の assets 機能を利用しており、link / YouTube / media asset の定期処理を Arq cron または invoke task として実行している。

従来の failed 系 task は、失敗状態のレコードが増えると同じ対象を何度も再処理し続け、cron 実行時間が伸びて timeout しやすくなる問題があった。fast-domain ではこれを抑えるため、failed retry 対象を `retry_after_days`, `max_retries`, `disabled_at` で絞り込む仕様を追加した。

この変更は fast-domain 内部の service / task 変更だけでなく、既存 DB に retry metadata カラムを追加する migration を伴う。そのため mine-py 側でも rollout 手順として扱う必要がある。

---

## Current state and problem

### Current state

fast-domain 側では commit `32df1a7 Add asset failed retry policy` により、次の仕様が追加された。

- `config.assets.failed_retry_after_days = 7`
- `config.assets.failed_max_retries = 5`
- failed task 共通引数:
  - `limit`
  - `retry_after_days`
  - `max_retries`
  - `force`
- `max_retries` 到達は自動再試行対象から外すだけで、`*_disabled_at` は自動セットしない
- `*_disabled_at` は operator または project-side 明示処理による恒久停止として扱う
- screenshot failed task も他の failed task と同じ default retry 設定を使う

追加 migration:

- `fast-domain/alembic/versions/k5f7a9c1d3e6_add_asset_failed_retry_metadata.py`

追加されるカラム:

| Table | Columns |
|---|---|
| `asset_items` | `verification_attempted_at`, `verification_retry_count`, `verification_disabled_at`, `verification_disabled_reason` |
| `asset_item_links` | `site_check_attempted_at`, `site_check_retry_count`, `site_check_disabled_at`, `site_check_disabled_reason` |
| `asset_item_links` | `screenshot_attempted_at`, `screenshot_retry_count`, `screenshot_disabled_at`, `screenshot_disabled_reason` |
| `asset_item_youtubes` | `thumbnail_attempted_at`, `thumbnail_retry_count`, `thumbnail_disabled_at`, `thumbnail_disabled_reason` |

### Problem

mine-py 側で DB migration を適用しないまま fast-domain を更新すると、service が参照する retry metadata カラムが存在せず、failed 系 task の実行時に DB エラーになる。

また、mine-py 側で cron 登録している failed task の再チェック数を安定させるには、default のまま使うか、mine-py のデータ量に合わせて `failed_retry_after_days` / `failed_max_retries` を調整するかを決める必要がある。

---

## Proposed change

### Proposal

mine-py 側で次の対応を行う。

1. fast-domain dependency を issue #093 対応後の revision / release へ更新する
2. mine-py の Alembic から fast-domain migration `k5f7a9c1d3e6` が見えることを確認する
3. migration が見えない場合は、同内容の migration を mine-py 側に取り込む
4. 開発 DB / staging DB / production DB に migration を適用する
5. `config_hook` で retry policy の default を採用するか、mine-py 向けに上書きする
6. Arq worker / cron を再起動し、新しい task 引数と DB schema を反映する
7. failed task の実行結果と TaskLog を確認し、timeout が緩和されることを確認する

推奨 default:

```python
config.assets.failed_retry_after_days = 7
config.assets.failed_max_retries = 5
```

mine-py 側の failed レコードが非常に多い場合は、まず default のまま migration 後の挙動を見てから、必要に応じて次のように調整する。

```python
config.assets.failed_retry_after_days = 14
config.assets.failed_max_retries = 3
```

手動再実行時は、必要に応じて `force=True` を使う。

```bash
poetry run invoke assets.verify-failed --force
poetry run invoke assets.link.check-sites-failed --force
poetry run invoke assets.link.sync-screenshots-failed --force
poetry run invoke assets.youtube.sync-thumbnails-failed --force
```

ただし `force=True` は `*_disabled_at` も無視するため、通常 cron では使わない。

### Non-goals

- mine-py 独自の asset UI 変更
- failed レコードの通知機能追加
- `*_disabled_at` を設定する管理 UI / 管理 task の実装
- fast-domain の retry policy 仕様変更
- failed task の cron 時刻再設計

---

## Impact

### Impact on mine-py

必須対応:

- fast-domain dependency 更新
- DB migration 適用
- migration chain / Alembic head の確認
- Arq worker の再起動

任意対応:

- `config.assets.failed_retry_after_days` の上書き
- `config.assets.failed_max_retries` の上書き
- 運用手順への `force=True` の説明追加
- `*_disabled_at` を手動で設定する operator 向け管理手順の検討

期待される効果:

- failed レコードが増えても、cron が毎回全 failed 対象を処理し続けにくくなる
- 一時的な失敗は一定間隔で再試行される
- 連続失敗が上限に達した対象は自動再試行から外れる
- 恒久停止と自動再試行停止の意味が分離される

注意点:

- `max_retries` に達したレコードは自動 cron から外れるため、必要なら個別調査または `force=True` で再実行する
- `*_disabled_at` は自動セットされないため、恒久停止にしたい対象は mine-py 側で明示的に設定する必要がある
- retry count は成功時に `0` へ戻る

### Impact on fast-domain

fast-domain 側の実装は issue #093 として完了済み。mine-py 対応のために追加の fast-domain 変更は不要。

---

## Migration or rollout notes

### 1. dependency 更新

mine-py 側で fast-domain を issue #093 対応後の version / commit へ更新する。

```bash
poetry update fast-domain
poetry install
```

Git dependency の場合は、commit `32df1a7` 以降を参照する。

### 2. migration visibility 確認

mine-py の Alembic 設定で fast-domain の migration version が見えることを確認する。

```bash
poetry run alembic heads
poetry run alembic history --verbose
```

期待する head / revision:

- `k5f7a9c1d3e6`

もし `k5f7a9c1d3e6` が見えない場合、mine-py 側の Alembic version location に fast-domain の migration が含まれていない可能性がある。その場合は、同内容の migration を mine-py 側の `alembic/versions/` に作成する。

### 3. migration 適用

```bash
poetry run alembic upgrade head
```

既存行に対しては `retry_count=0`, `disabled_reason=""` の server default を使って追加し、その後 server default を外す。既存データの手動 backfill は不要。

### 4. worker restart

DB migration 後、Arq worker / cron worker を再起動する。

```bash
poetry run invoke tasks.worker-start
```

mine-py 側で process manager / Docker / systemd を使っている場合は、その運用手順に従って再起動する。

### 5. smoke check

```bash
poetry run invoke assets.verify-failed --limit 5
poetry run invoke assets.link.check-sites-failed --limit 5
poetry run invoke assets.link.sync-screenshots-failed --limit 5
poetry run invoke assets.youtube.sync-thumbnails-failed --limit 5
```

確認観点:

- DB column missing error が出ない
- task が `retry_after_days` / `max_retries` を受け付ける
- TaskLog が success / error の終端状態へ遷移する
- cron が timeout しにくくなる

---

## Related files

- `fast-domain/src/fast_domain/assets/config.py`
- `fast-domain/src/fast_domain/assets/services/retry_policy.py`
- `fast-domain/src/fast_domain/assets/services/asset_verification_service.py`
- `fast-domain/src/fast_domain/assets/services/link_site_check_service.py`
- `fast-domain/src/fast_domain/assets/services/link_screenshot_sync_service.py`
- `fast-domain/src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`
- `fast-domain/src/fast_domain/assets/tasks/assets/verification.py`
- `fast-domain/src/fast_domain/assets/tasks/assets/link.py`
- `fast-domain/src/fast_domain/assets/tasks/assets/youtube.py`
- `fast-domain/alembic/versions/k5f7a9c1d3e6_add_asset_failed_retry_metadata.py`
- `fast-domain/docs/guides/assets/configuration.md`
- `fast-domain/docs/issues/completed/093_asset_failed_retry_policy.md`
- `mine-py/alembic/versions/`
- `mine-py/src/config_hook.py`
- `mine-py/docs/issues/active/`

---

## Discussion log

### 2026-04-25

- fast-domain issue #093 として asset failed retry policy を実装した
- `max_retries` 到達は自動再試行停止、`*_disabled_at` は明示的な恒久停止として分離する方針にした
- screenshot failed task も他の failed task と同じ default retry 設定を使う方針にした
- mine-py 側では DB migration と worker 再起動が必要になるため、本 proposal として切り出した

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
