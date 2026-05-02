# Issue: Assets tag follow-up API contract

## ステータス
- **作成日**: 2026-05-02
- **完了日**: 2026-05-02
- **優先度**: 中
- **複雑度**: 中
- **Source**: `mine-py/docs/proposals/016_fast_domain_assets_tag_followup_api.md`

## 問題説明
`GET /assets/items` の tag filter は導入済みだったが、クライアントが OpenAPI 契約として依存するには次が不足していた。

- `tags` query の OR / case handling / dedup / total / pagination 前 filter の説明
- asset response の `tags` が常に配列になる契約
- 複数 item / 複数 tag をまとめて削除する bulk remove API
- tag name validation の schema / docs 反映
- tag filter / tag load / bulk mutation に必要な index の確認

## 実装内容
- tag name validation / normalization helper を追加した。
- tag name は trim 後に case-fold して保存・検索する契約にした。
- `GET /assets/items` の `tags` query description を OpenAPI 上で詳細化した。
- `GET /assets/items` の `total` を pagination 前の件数として返すようにした。
- asset response schema / serializer で `tags: []` を常に返すようにした。
- `POST /assets/tags/bulk-remove` を追加し、部分成功を `updated_items` / `failed_pairs` で返すようにした。
- tag link の双方向複合 index と `lower(asset_item_tags.name)` index を model / migration に追加した。
- assets guide に tag filter / validation / bulk remove / index の契約を反映した。

## 検証
- `poetry run python -m compileall -q src/fast_domain/assets tests/unit_tests/assets tests/integration_tests/assets`
  - passed
- `poetry run pytest tests/unit_tests/assets/test_asset_serializers.py tests/unit_tests/assets/test_asset_tag_service.py tests/integration_tests/assets/test_asset_items_tag_filter.py --no-cov -q`
  - 28 passed
- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - 320 passed, 1 skipped
- `poetry run alembic heads`
  - `o9d1e3f5a7b0 (head)`
- `poetry run alembic upgrade n8c0d2e4f6a9:o9d1e3f5a7b0 --sql`
  - generated expected index DDL
- PostgreSQL 16 temporary database EXPLAIN
  - representative tag filter used `ix_asset_item_tags_lower_name`
  - larger link-table plan avoided full table scans and used indexed tag lookup / link lookup
- `poetry run e2e video --cases all`
  - passed

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/testing/assets_testing.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/016_fast_domain_assets_tag_followup_api.md`
