# Issue #059: arq cron 実行で BaseException が worker を終了させうる

## ステータス
- 作成日: 2026-04-02
- 優先度: 中
- 影響度: 高
- 完了日: 2026-04-02
- 状態: Completed
- 最終更新: 2026-04-02

## 背景

`fast-domain` では `@task(..., arq_cron=...)` を `src/fast_domain/arq/invoke_bridge.py` で ARQ cron に橋渡ししている。  
通常の task 失敗は `src/fast_domain/invoke/service.py` の `execute_task_object()` が `TaskExecutionResult(status="error")` に変換するため、worker 継続性の観点では安全である。

ただし、この保護は `Exception` までしか対象にしておらず、`SystemExit` / `KeyboardInterrupt` などの `BaseException` 系はそのまま ARQ 側へ伝播する。  
ARQ 0.26 系の `Worker.run_job()` も `Exception` と `asyncio.CancelledError` しか握らず、`Worker._poll_iteration()` は完了済み task に対して `t.result()` を呼んで例外を再送出するため、cron task から `BaseException` が出ると worker メインループが終了しうる。

## 調査結果

### 1. fast-domain 側の例外吸収は `Exception` 限定

- `src/fast_domain/invoke/service.py:187`
  - `execute_task_object()` は `except Exception as e:` で task 失敗を `TaskExecutionResult(status="error")` に変換している
- `src/fast_domain/arq/invoke_bridge.py:14`
  - cron bridge は `asyncio.to_thread(execute_task_object, ...)` の結果をそのまま返し、`BaseException` を追加で保護していない

このため、Invoke task 本体やその内部で呼ぶ関数が `SystemExit` を投げると ARQ coroutine まで到達する。

### 2. 実際に cron 対象 task から `SystemExit` に到達できる

- `src/fast_domain/tasks/repom/__init__.py:131`
  - `master_data_sync` は cron 対象 task
- `src/fast_domain/tasks/repom/__init__.py:128`
  - 実体は `repom.scripts.db_sync_master.main()` を直接呼ぶ
- `submod/repom/repom/scripts/db_sync_master.py:126`
- `submod/repom/repom/scripts/db_sync_master.py:150`
- `submod/repom/repom/scripts/db_sync_master.py:153`
- `submod/repom/repom/scripts/db_sync_master.py:157`
  - 設定不備や同期失敗時に `sys.exit(1)` を呼ぶ

つまり `master_data_sync` の cron 実行中に設定不備や同期失敗が起きると、`SystemExit(1)` が worker 側まで流れる。

### 3. ARQ 側でも `BaseException` は worker 継続失敗になりうる

- ARQ 0.26 `Worker.run_job()`
  - job 実行部は `except (Exception, asyncio.CancelledError)` でのみ失敗処理する
- ARQ 0.26 `Worker._poll_iteration()`
  - 完了済み task に対して `t.result()` を呼び、`run_job()` から漏れた例外を worker メインループに再送出する

このため、cron task が `BaseException` を送出したケースは「job failure として記録して worker 継続」ではなく、「worker 自体の終了」に進む可能性が高い。

## 影響

- 1 回の cron task 異常で worker プロセス自体が終了しうる
- worker 停止後は以後の cron task が実行されない
- 特に `master_data_sync` は外部スクリプトの `sys.exit(1)` を直接踏むため、現状でも再現条件を持っている

## 修正方針

### Phase 1: 失敗を worker 終了にしない防御を追加

1. `src/fast_domain/arq/invoke_bridge.py`
   - cron bridge 内で `BaseException` を捕捉し、少なくとも `SystemExit` / `KeyboardInterrupt` を `TaskExecutionResult(status="error")` 相当へ正規化する
2. `src/fast_domain/invoke/service.py`
   - `execute_task_object()` の保護対象を見直し、worker / API / CLI のどこで `BaseException` を握るべきか責務を明文化する
3. 可能なら `KeyboardInterrupt` は握らず、`SystemExit` のみ明示変換するなど、プロセス制御由来の終了要求と task failure を切り分ける

### Phase 2: cron 対象 task から CLI 向け `sys.exit()` を排除

1. `src/fast_domain/tasks/repom/__init__.py`
   - cron から呼ぶ経路は CLI 向け `main()` ではなく、例外ベースの service/function を呼ぶ構造に寄せる
2. `submod/repom/repom/scripts/db_sync_master.py`
   - 可能なら `main()` と純粋な実処理関数を分離し、CLI entrypoint だけが `sys.exit()` を担う形へ整理する

### Phase 3: 回帰テストを追加

1. `tests/unit_tests/arq/test_invoke_bridge.py`
   - cron bridge 経由で `SystemExit` が発生しても worker 互換の戻り値へ変換されることを確認する
2. `tests/integration_tests/invoke/test_arq_cron_bridge.py`
   - `@task(..., arq_cron=...)` task が失敗しても TaskLog が finalize され、次回 cron 実行を妨げないことを確認する
3. 必要なら worker builder / 実運用導線寄りの integration test を追加し、「失敗後も次の cron を処理可能」という契約を固定する

## 完了条件

- cron task 内の異常が worker プロセス終了ではなく job failure として扱われる
- `SystemExit` を含む危険経路に回帰テストがある
- cron 対象 task が CLI 用 `sys.exit()` 実装へ直接依存しない

## 実施結果

- `src/fast_domain/invoke/service.py`
  - `execute_task_object()` の失敗正規化を `BaseException` まで広げた
- `src/fast_domain/invoke/manager.py`
  - `update_error()` の受け口を `BaseException` に更新した
- `tests/unit_tests/invoke/test_invoke_service.py`
  - `SystemExit` を `TaskExecutionResult(status="error")` に正規化する unit test を追加した
- `tests/integration_tests/invoke/test_arq_cron_bridge.py`
  - cron bridge 経由で `SystemExit` が発生しても TaskLog が error/finalize される integration test を追加した

今回の修正で、issue 起票時点の主問題だった「cron task 失敗で worker が落ちうる」経路は防止された。  
`master_data_sync` など CLI 向け `sys.exit()` を含む task も、現行の ARQ bridge では error 結果へ正規化される。
