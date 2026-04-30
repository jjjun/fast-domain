# Issue 108: YouTube download request enqueue/cancel lifecycle の整理

## ステータス

- 作成日: 2026-04-30
- 状態: active
- 優先度: 中
- 複雑度: 中

## 問題説明

`POST /assets/youtubes/{item_id}/download-request` は、asset を `queued` に更新してから
ARQ enqueue を実行し、成功後に `download_task_log_id` / `download_arq_job_id` を保存する。
enqueue 失敗時は `failed` に戻す処理があるが、DB commit と ARQ enqueue の間で API process が
停止した場合、ARQ job が存在しない `queued` asset が残る可能性がある。

また、`PATCH /assets/youtubes/{item_id}/download` で `download_requested=false` にしても、
既に queued になった ARQ job は cancel されない。現行 guide では「settings update only」と
明記したが、運用 UX と recovery path は未整理。

## 期待される動作

次のどちらかの方針を明確に実装する。

- enqueue 成功後に lifecycle をまとめて commit し、失敗時は queued 状態を作らない
- stale queued asset を検出して failed に戻す recovery task / cron を追加する

さらに、`PATCH download_requested=false` の意味を次のいずれかで確定する。

- queued ARQ job の cancel / abort を試みる
- cancel しない仕様を維持し、client が見るべき状態と operator recovery 手順を明文化する

## 実装計画

1. ARQ job id / TaskLog id の作成順序と失敗パターンを確認する
2. DB transaction と enqueue の境界を設計する
3. queued stale recovery または enqueue order 変更を実装する
4. `PATCH download_requested=false` の cancel semantics を決める
5. integration test と guide を更新する
6. YouTube runtime E2E を実行する

## 完了基準

- API process interruption / enqueue failure 時の残留 `queued` リスクが実装または recovery path で扱われている
- `PATCH /assets/youtubes/{id}/download` の queued job への影響が実装または guide に明記されている
- assets integration tests が通る
- `poetry run e2e youtube` が通る、または未実行理由とリスクが記録されている

## 関連ドキュメント

- [#107: YouTube asset download API リファクタリング候補の整理と第一弾対応](../completed/107_youtube_download_api_refactor_candidates.md)
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Configuration](../../guides/assets/configuration.md)
