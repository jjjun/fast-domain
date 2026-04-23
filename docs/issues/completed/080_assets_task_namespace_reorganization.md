# Issue: assets task namespace reorganization

## ステータス

- **作成日**: 2026-04-23
- **優先度**: 中
- **複雑度**: 中
- **完了日**: 2026-04-23

## 問題説明

`assets` feature の Invoke task が増え、`poetry run invoke -l` の一覧で link / youtube / generic asset の処理が混在している。

現行名は `assets.check-link-sites` や `assets.sync-youtube-thumbnails` のように operation 起点の名前になっており、asset type ごとのまとまりが見えにくい。

## 期待される動作

asset type を namespace として表現し、一覧表示で関連タスクがまとまる。

- link 系: `assets.link.*`
- youtube 系: `assets.youtube.*`
- generic asset lifecycle / verification: `assets.*`

過去互換は考慮せず、旧タスク名は残さない。

## 実装計画

1. 現行の `fast_domain.assets.tasks.assets` を機能別 module へ分割する
2. link task を `assets.link.*` として登録する
3. youtube task を `assets.youtube.*` として登録する
4. generic lifecycle / verification task は `assets.purge`, `assets.restore`, `assets.verify`, `assets.verify-failed`, `assets.verify-stale` に整理する
5. arq / invoke task discovery の期待値テストを新名へ更新する
6. proposal / guide 上のタスク名を現行名へ更新する

## 完了基準

- [x] `poetry run invoke -l` 相当の discovery で新 namespace 名が出る
- [x] arq cron 登録名が新 namespace 名になる
- [x] 旧 `assets.check-link-sites` などのタスク名は現行 discovery に残らない
- [x] 関連 unit / integration test が通る

## 実装結果

- `src/fast_domain/assets/tasks/assets.py` を `src/fast_domain/assets/tasks/assets/` package に分割した
- generic task は `assets.purge`, `assets.restore`, `assets.verify`, `assets.verify-failed`, `assets.verify-stale` として登録するようにした
- link task は `assets.link.*` として登録するようにした
- youtube task は `assets.youtube.*` として登録するようにした
- arq worker / invoke discovery / assets task tests を新 task 名に更新した
- guide / proposal の現行 task 名を新 namespace に更新した

検証:

- `poetry run pytest tests/unit_tests/assets/test_asset_tasks.py tests/unit_tests/assets/test_arq_worker.py tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/invoke/test_loader.py tests/unit_tests/invoke/test_invoke_tasks.py tests/unit_tests/invoke/test_invoke_service.py tests/integration_tests/assets/test_arq_worker_cron_settings.py tests/integration_tests/assets/test_asset_purge_task.py tests/integration_tests/assets/test_asset_verification.py -q` -> 70 passed
- `poetry run invoke -l` -> `assets.link.*` / `assets.youtube.*` / generic `assets.*` の新 task 名を確認

## 関連ドキュメント

- `docs/guides/README.md`
- `docs/guides/assets/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/testing/assets_testing.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/arq/arq_registry_and_defs.md`
