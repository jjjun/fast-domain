# Issue: AssetLinkRegistry の複数 asset_id cleanup dispatch API を検討する

## ステータス

- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 低
- **複雑度**: 中
- **状態**: 完了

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

## 対応内容

- `AssetLinkRegistry` に `soft_delete_for_assets()`,
  `async_soft_delete_for_assets()`, `purge_for_assets()` を追加した。
- 単数 API は複数 API へ委譲するようにして、rowcount と flush の扱いを揃えた。
- 複数 API は asset id を重複排除し、登録 model ごとに
  `asset_fk IN (...)` の statement を 1 つ発行する。
- 空の asset id list は statement を発行せず `0` を返す。
- 現行 purge 経路は sync session のため、async purge helper は追加していない。
- guide に複数 API と async purge 未追加の理由を明記した。
