# Issue: YouTube runtime E2E purge can fail on Windows file lock

## ステータス

- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 問題説明

dependency update verification during Issue #123 found that runtime YouTube E2E
could reach the purge step and then fail on Windows because the downloaded media
file was still transiently locked:

```text
ServiceError Failed to purge asset 102: [WinError 32] The process cannot access the file because it is being used by another process
```

The download modes themselves completed successfully with `--skip-purge`, so the
failure was scoped to physical file deletion during purge cleanup.

Two Windows runtime findings were also confirmed:

- The local default port `8112` can fall inside a Windows excluded port range.
- `PYTHONIOENCODING=utf-8` avoids console encoding failures when subprocess
  output contains non-ASCII symbols.

## 対応内容

- `AssetPurgeService` の physical file deletion にだけ retry/backoff を追加した。
- `FileNotFoundError` は idempotent success として扱う既存挙動を維持した。
- active lifecycle の YouTube download delete API は従来どおり file lock を
  409 として返し、状態を reset しない契約を維持した。
- `assets.purge --retention-days 0` が CLI 経由で string を受けた場合に
  `timedelta(days=...)` で落ちる問題も同時に修正した。

## 検証

- `poetry run pytest tests/integration_tests/assets/test_asset_purge_service.py tests/integration_tests/assets/test_asset_purge_task.py --no-cov`: `13 passed`
- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets tests/unit_tests/test_youtube_asset_download_e2e_script.py tests/unit_tests/test_video_asset_verification_e2e_script.py --no-cov`: `346 passed, 1 skipped`
- `FAST_DOMAIN_SERVER_PORT=49156 PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:49156 youtube --sample-index 2`: pass
- `FAST_DOMAIN_SERVER_PORT=49157 PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:49157 video --cases all`: pass
- `poetry run pytest --no-cov`: `997 passed, 11 skipped`

## 完了基準

- YouTube runtime E2E が purge 有効のまま Windows で完走する。
- Asset purge が upload root 外の path を拒否する既存契約を維持する。
- 直接 delete API の file lock response 契約を維持する。
- Runtime E2E と関連 unit/integration tests が通る。

## 関連ドキュメント

- [Assets Testing](../../guides/testing/assets_testing.md)
- [Assets Guide](../../guides/assets/README.md)
- [Issue #123: dependency inventory update and cleanup](./123_dependency_inventory_update_and_cleanup.md)
