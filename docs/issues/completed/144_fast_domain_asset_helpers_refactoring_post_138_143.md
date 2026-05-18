# Issue: #138-#143 後の asset / exception helper リファクタリング

## ステータス

- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 背景

#138-#143 で追加した asset link / ingestion / cleanup / exception helper を読み直し、
重複・contract 不明瞭・一部の無駄な処理を整理する inventory issue として作成した。

## 対応内容

- `asset_link_lifecycle` に soft-delete 判定を集約した。
  - `is_deleted(row)`
  - `not_deleted_filter(model)`
- `asset_link_helpers` を SQLAlchemy 2.0 style の `select()` / `delete()` + `session.execute()` に移行した。
- soft-delete contract を明確化した。
  - 新規 model は `deleted_at` 推奨。
  - 互換目的で `is_deleted` も helper / cleanup registry でサポート。
  - どちらもない model は silent fallback せず contract error とする。
- `AssetLinkRegistry` の soft-delete dispatch が `deleted_at` / `is_deleted` の両方に対応した。
- `sync_role_asset_links` の role missing 判定を role index 化し、毎回 full scan しないようにした。
- `sync_child_thumbnail_asset_links` の status 更新を値比較してから行い、無変更 status による空 flush を避けた。
- ingestion error callback label から raw URL を外し、URL host のみ渡すようにした。
- `AssetCreateService` の file-backed create と uploaded create-or-get helper の共通処理を内部 helper に寄せた。
- `_find_existing_uploaded_asset` が asset type に応じた relation だけを `selectinload()` するようにした。
- `register_exception_handlers()` から `app.middleware_stack = None` の直接代入を撤去した。
  - startup/lifespan 登録後に既存 `ExceptionMiddleware` がある場合は handler table を同期する。
- guide を更新した。
  - link model contract
  - soft-delete column policy
  - `AssetTitleService.resolve_role_title()` usage
  - registry の sync/async 提供範囲
  - exception handler の user-facing message contract

## 分離した残タスク

- `docs/issues/active/145_asset_link_registry_batch_cleanup_dispatch.md`
  - 複数 `asset_id` をまとめて cleanup dispatch する API は今回の整理から分離した。

## 検証

```bash
uv run pytest tests/unit_tests/assets/test_asset_link_helpers.py tests/unit_tests/assets/test_asset_link_lifecycle.py tests/unit_tests/assets/test_asset_link_cleanup_registry.py tests/unit_tests/assets/test_asset_create_service.py tests/unit_tests/test_exception_handlers.py --no-cov -q
uv run pytest tests/unit_tests/assets --no-cov -q
uv run pytest tests/integration_tests/assets --no-cov -q
uv run e2e video --cases all
```

YouTube download 本体は変更していないため `uv run e2e youtube` は未実行。
