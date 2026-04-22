# Issue: Invoke-Arq on-demand timeout metadata と TaskLog 終端状態保護

## ステータス

- **作成日**: 2026-04-22
- **優先度**: 高
- **複雑度**: 中
- **完了日**: 2026-04-22

## 背景

mine-py の `ani-niconico.crawl-detail` を API 経由で非同期実行した際、ARQ worker 側で約 300 秒後に `TimeoutError` が発生した。

一方で fast-domain の on-demand invoke job は `asyncio.to_thread(execute_task_object, ...)` で同期 task を別スレッド実行しているため、ARQ の await 側が timeout / cancel されても同期 task 本体は継続し得る。その結果、worker ログでは timeout failure になった後、別スレッド側が TaskLog を `success` へ更新してしまい、worker 状態と TaskLog 状態が不整合になる可能性がある。

mine-py 側では短期対応として batch size を下げたが、API async 実行時の timeout 契約と TaskLog 終端状態の保護は fast-domain 側に残る。

## 問題説明

fast-domain の invoke task と ARQ bridge には cron と on-demand の 2 経路がある。

- cron 経路
  - `@task(..., arq_cron={"timeout": ..., "max_tries": ...})` を指定できる
  - `register_invoke_task_crons()` が `registry.cron(..., timeout=..., max_tries=...)` へ渡す
- on-demand 経路
  - `@task(api_enabled=True)` が API async 実行用 job として worker に登録される
  - `register_invoke_task_jobs()` は `registry.job(...)` に `timeout` / `max_tries` を渡していない
  - task 単位で ARQ timeout を宣言する metadata がない

また、`TaskLogManager.finalize()` は現在の status を見ずに、`error_type` がなければ `success` にする。ARQ timeout 側で TaskLog を error / timeout にしたとしても、後続スレッド完了時に `success` へ上書きされる余地がある。

## 期待される動作

- API async 実行の on-demand invoke job でも task ごとに ARQ timeout / retry を設定できる
- timeout metadata 未指定時の挙動が docs 上で明確である
- ARQ timeout 後に TaskLog が error / timeout として確定した場合、後続の同期 task 完了で `success` へ戻らない
- `asyncio.to_thread()` 上の同期 task は ARQ timeout だけでは強制停止できない、という制約が公式 guide に明記されている

## 実装計画

1. 関連 guide と現行実装を再確認する
   - `docs/guides/invoke/README.md`
   - `docs/guides/invoke/tracked_task.md`
   - `docs/guides/arq/arq_integration.md`
   - `docs/guides/arq/arq_registry_and_defs.md`
   - `src/fast_domain/arq/invoke_bridge.py`
   - `src/fast_domain/invoke/decorators.py`
   - `src/fast_domain/invoke/manager.py`
   - `src/fast_domain/invoke/service.py`

2. on-demand job 用 metadata を追加する
   - `@task(..., arq_job={...})` を追加する
   - 許可キーはまず `timeout`, `max_tries` に限定する
   - `arq_timeout=...` 単独案は採用せず、既存 `arq_cron` と対称な dict metadata を優先する
   - unknown key は `arq_cron` と同様に `TypeError` で fail-fast する

3. `register_invoke_task_jobs()` に metadata 反映を追加する
   - `task_obj.arq_job` を読み取る
   - `registry.job(..., timeout=..., max_tries=...)` へ渡す
   - metadata 未指定時は現行どおり `None` を渡し、ARQ default に委ねる

4. TaskLog の終端状態保護を追加する
   - 終端状態を `success`, `error` として扱う
   - `timeout` status を追加するか、timeout は `error` + `error_type="TimeoutError"` とするかを実装前に決める
   - 最小対応では既存 schema への影響を抑えるため、`error` として確定する案を優先する
   - `finalize()` は既に終端状態の log を `success` へ上書きしない
   - `mark_running()` も終端状態を `running` へ戻さない

5. ARQ timeout / cancellation 時の TaskLog 更新点を整理する
   - `create_invoke_job_task()` の runner 側で `asyncio.TimeoutError` / `asyncio.CancelledError` を扱う余地を確認する
   - ARQ が runner の外側で timeout を発生させる場合、bridge 側で捕捉できない可能性があるため、TaskLogManager の終端ガードを必須防衛線にする
   - 捕捉可能な cancellation では TaskLog を error として更新する helper を追加する

6. docs を更新する
   - on-demand invoke job の `arq_job` metadata を `arq_integration.md` に追加する
   - `arq_cron["timeout"]` は長時間 task で明示することを強調する
   - `asyncio.to_thread()` 上の同期 task は timeout だけでは強制停止できないことを書く
   - 長時間 task は小さい batch、冪等性、再実行可能性を保つ運用を推奨する

7. テストを追加する
   - `@task(arq_job={"timeout": 900, "max_tries": 1})` が metadata として保存される
   - unsupported key が `TypeError` になる
   - `register_invoke_task_jobs()` が `registry.job()` に timeout / max_tries を渡す
   - TaskLog が `error` 確定後に `finalize()` で `success` へ戻らない
   - 可能なら cancellation 捕捉時に TaskLog が error 更新される unit test を追加する

## 完了基準

- [x] on-demand API async 実行用 invoke job に task 単位の `timeout` / `max_tries` を設定できる
- [x] 既存の `arq_cron` 経路は後方互換のまま動作する
- [x] TaskLog の終端状態が後続 finalize により不正に success へ上書きされない
- [x] invoke / arq guide に timeout 契約と同期 task cancel 不能性が明記されている
- [x] 関連 unit test が追加され、既存 invoke / arq test が通る

## 実装結果

- `@task(..., arq_job={"timeout": ..., "max_tries": ...})` を追加した
- `register_invoke_task_jobs()` が `arq_job` metadata を `registry.job()` へ渡すようにした
- on-demand invoke job runner が `asyncio.CancelledError` / `asyncio.TimeoutError` を捕捉できた場合、TaskLog を error として finalize するようにした
- `TaskLogManager` に終端状態ガードを追加し、`success` / `error` から別状態へ戻らないようにした
- invoke / arq guide に on-demand timeout metadata、cron timeout 推奨、`asyncio.to_thread()` の cancel 不能性、長時間 task の運用前提を追記した

検証:

- `poetry run pytest tests\unit_tests\arq tests\unit_tests\invoke tests\integration_tests\invoke -q` -> 167 passed
- フルテスト -> passed（2026-04-22、ユーザー確認）

## 関連ドキュメント

- `docs/guides/invoke/README.md`
- `docs/guides/invoke/tracked_task.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/arq/arq_registry_and_defs.md`
- mine-py proposal: `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/004_fast_domain_invoke_arq_timeout_contract.md`
- mine-py issue: `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/issues/active/116_ani_niconico_crawl_detail_api_arq_timeout.md`
