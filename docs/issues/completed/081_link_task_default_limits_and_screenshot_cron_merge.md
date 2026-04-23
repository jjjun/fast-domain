# Issue: link task default limits and screenshot cron merge

## ステータス

- **作成日**: 2026-04-23
- **優先度**: 中
- **複雑度**: 低
- **完了日**: 2026-04-23

## 問題説明

`assets.link.sync-pending-screenshots` は `assets.link.sync-screenshots` の `mode="none"` 実行と実質的に同じ処理であり、タスク一覧上の管理対象を増やしている。

また、cron 実行時に引数を渡せないため、統合する場合は `assets.link.sync-screenshots` 側に安全な既定 `limit` を持たせる必要がある。`assets.link.check-sites` も同じ理由で、引数なし cron 実行の対象件数を抑える既定値が必要。

## 期待される動作

- `assets.link.sync-screenshots` は引数なしで `mode="none", limit=50` として動く
- `assets.link.sync-screenshots` が毎日 05:00 の cron を担う
- `assets.link.sync-pending-screenshots` は削除する
- `assets.link.check-sites` は引数なしで `mode="unknown", limit=50` として動く

## 実装計画

1. `assets.link.check-sites` の `limit` default を `50` にする
2. `assets.link.sync-screenshots` の `limit` default を `50` にし、05:00 cron を付与する
3. `assets.link.sync-pending-screenshots` を削除する
4. arq / invoke discovery の期待値を更新する
5. docs / proposal のタスク一覧を更新する
6. unit test で default limit を確認する

## 完了基準

- [x] `assets.link.sync-pending-screenshots` が discovery / cron に残らない
- [x] `assets.link.sync-screenshots` が 05:00 cron に登録される
- [x] `assets.link.check-sites` と `assets.link.sync-screenshots` の引数なし実行が `limit=50` を渡す
- [x] 関連 unit test が通る

## 関連ドキュメント

- `docs/guides/assets/configuration.md`
- `docs/proposals/003_mine_py_link_asset_site_check_and_screenshot.md`
