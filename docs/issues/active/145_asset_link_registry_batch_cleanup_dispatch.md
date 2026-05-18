# Issue: AssetLinkRegistry の複数 asset_id cleanup dispatch API を検討する

## ステータス

- **作成日**: 2026-05-18
- **優先度**: 低
- **複雑度**: 中

## 背景

`AssetLinkRegistry` は現在、1 つの `asset_id` に対して登録 model ごとに
soft-delete / purge statement を発行する。

現在の public API:

- `soft_delete_for_asset(session, asset_id)`
- `async_soft_delete_for_asset(session, asset_id)`
- `purge_for_asset(session, asset_id)`

asset purge / soft-delete の通常経路は 1 asset 単位なので現状の API で問題ない。
一方、将来 project 側で複数 asset をまとめて purge / cleanup する運用を追加した場合、
`asset_id` 数 × 登録 model 数の statement が発行される。

## 検討内容

- `soft_delete_for_assets(session, asset_ids)` の追加要否
- `async_soft_delete_for_assets(session, asset_ids)` の追加要否
- `purge_for_assets(session, asset_ids)` の追加要否
- `WHERE asset_fk IN (...)` による一括 dispatch と rowcount の扱い
- 既存単数 API から複数 API へ委譲するかどうか

## 完了条件

- 複数 asset cleanup API を追加するか、現状維持するかが guide に明記されている。
- 追加する場合は unit test がある。
- 追加しない場合は、現状の purge / soft-delete 経路が 1 asset 単位である理由が残っている。
