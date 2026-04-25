# Issue 093: asset failed task の再試行ポリシーを統一する

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 中
- **複雑度**: 中

## 問題説明

次の failed 系 task は、失敗状態のレコードを `limit` 件まで再処理する。

- `assets.verify-failed`
- `assets.link.check-sites-failed`
- `assets.link.sync-screenshots-failed`
- `assets.youtube.sync-thumbnails-failed`

failed レコードが蓄積すると、cron 実行ごとに同じ失敗対象を繰り返し処理し続け、処理時間が伸びて timeout しやすくなる。現状は「N 日以降に再試行」「最大リトライ回数」「明示的な恒久停止」を表す共通仕様がなく、運用判断もタスクごとにばらついていた。

## 実装結果

- `AssetConfig` に `failed_retry_after_days=7` と `failed_max_retries=5` を追加した
- verification / link site check / link screenshot / YouTube thumbnail に retry metadata を追加した
- Alembic migration `k5f7a9c1d3e6_add_asset_failed_retry_metadata.py` を追加した
- failed retry 対象判定を `fast_domain.assets.services.retry_policy` に共通化した
- 4 つの failed task に `retry_after_days`, `max_retries`, `force` を追加した
- 成功時は retry count を `0` に戻し、失敗時は attempted timestamp と retry count を更新するようにした
- `max_retries` 到達は自動再試行対象から外すだけにし、`*_disabled_at` は自動セットしない仕様にした
- screenshot も他の failed task と同じ default retry 設定を使うようにした
- assets guide / testing guide を更新した

## 完了基準

- 4 つの failed task が同じ引数名と同じ retry policy を持つ
- failed retry 対象は retry window / max retries / disabled によって絞り込まれる
- `max_retries` 到達時に `disabled_at` は自動セットされない
- `force=True` では通常の failed 対象制限を無視して再処理できる
- docs/guides/assets/ に運用仕様が記載されている
- 関連 unit tests / assets tests が通る

## 検証

```bash
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets -q
poetry run alembic heads
git diff --check
```

結果:

- `220 passed, 1 skipped`
- Alembic head: `k5f7a9c1d3e6`
- diff whitespace check passed

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
