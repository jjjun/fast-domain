# Issue: YouTube runtime E2E purge can fail on Windows file lock

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 問題説明
Dependency update verification during Issue #123 found that `poetry run e2e all`
can reach the YouTube purge step and then fail on Windows because the downloaded
media file is still locked:

```text
ServiceError Failed to purge asset 102: [WinError 32] The process cannot access the file because it is being used by another process
```

The same run completed the video E2E first, and a follow-up YouTube E2E with
`--skip-purge` completed all download modes successfully. The failure is therefore
scoped to runtime purge cleanup after media download/probe on Windows, not to
download execution itself.

Two environment-specific findings were also confirmed:

- Windows excluded port range included `8041-8140`, so the local default `8112`
  could not be used.
- `PYTHONIOENCODING=utf-8` was required to avoid a `UnicodeEncodeError` from
  checkmark output during startup.

## 期待される動作
- Runtime E2E can purge downloaded YouTube media on Windows after probing media
  endpoints.
- E2E startup guidance makes it clear that `FAST_DOMAIN_SERVER_PORT` must match
  `--base-url` when overriding the port.
- Windows console encoding should not block E2E startup.

## 実装計画
1. Reproduce with:
   `FAST_DOMAIN_SERVER_PORT=<non-excluded-port> PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:<port> youtube`.
2. Confirm whether the lock is held by the E2E client stream, Starlette
   `FileResponse`, yt-dlp/ffmpeg output handling, or Windows delayed file handle
   release.
3. Add a narrowly scoped retry/backoff for purge file deletion if the lock is
   transient, or adjust the E2E probe/cleanup flow if the client keeps the handle
   open.
4. Add a regression test for purge retry behavior or E2E cleanup behavior.
5. Document Windows E2E environment variables if the startup findings remain
   necessary.

## 完了基準
- `poetry run e2e youtube` can complete with purge enabled on Windows, or the
  remaining unsupported condition is documented with a stable workaround.
- Existing unit/integration tests pass.
- Asset purge behavior still refuses paths outside the upload root.

## 関連ドキュメント
- [Assets Testing](../../guides/testing/assets_testing.md)
- [Assets Guide](../../guides/assets/README.md)
- [Issue #123: dependency inventory update and cleanup](./123_dependency_inventory_update_and_cleanup.md)
