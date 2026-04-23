# Issue: youtube thumbnail pending cron merge

## ステータス

- **作成日**: 2026-04-23
- **優先度**: 中
- **複雑度**: 低
- **完了日**: 2026-04-23

## 問題説明

`assets.youtube.sync-pending-thumbnails` は `assets.youtube.sync-thumbnails` の `mode="none"` 実行と実質的に同じ処理であり、タスク一覧上の管理対象を増やしている。

## 期待される動作

- `assets.youtube.sync-thumbnails` は引数なしで `mode="none", limit=100` として動く
- `assets.youtube.sync-thumbnails` が毎日 04:00 の cron を担う
- `assets.youtube.sync-pending-thumbnails` は削除する

## 実装計画

1. `assets.youtube.sync-thumbnails` の `limit` default を `100` にする
2. `assets.youtube.sync-thumbnails` に 04:00 cron を付与する
3. `assets.youtube.sync-pending-thumbnails` を削除する
4. arq / invoke discovery の期待値を更新する
5. docs のタスク一覧を更新する
6. unit test で default limit を確認する

## 完了基準

- [x] `assets.youtube.sync-pending-thumbnails` が discovery / cron に残らない
- [x] `assets.youtube.sync-thumbnails` が 04:00 cron に登録される
- [x] `assets.youtube.sync-thumbnails` の引数なし実行が `limit=100` を渡す
- [x] 関連 unit test が通る

## 関連ドキュメント

- `docs/guides/assets/configuration.md`
