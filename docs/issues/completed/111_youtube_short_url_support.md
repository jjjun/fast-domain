# Issue: YouTube short URL support

## ステータス
- **作成日**: 2026-05-01
- **完了日**: 2026-05-01
- **優先度**: 中
- **複雑度**: 低

## 問題説明
YouTube asset registration should explicitly support shared short URLs such as
`https://youtu.be/Tvx-jhw2WJY?si=YF0_QCp59raNv_5b`.

The current extraction logic has partial support for `youtu.be/<video_id>`, but
the query-param short URL format is not covered by tests and the stored URL can
remain in the shared short form.

## 期待される動作
- `https://youtu.be/<video_id>?si=...` can be registered as a YouTube asset.
- The asset identity is still based on `video_id`.
- The stored `youtube_url` uses canonical watch form:
  `https://www.youtube.com/watch?v=<video_id>`.
- Invalid non-YouTube URLs are still rejected.

## 実装計画
1. YouTube URL parsingを host/path/query ベースに整理する。
2. metadata response の `youtube_url` を canonical watch URL に統一する。
3. unit / integration tests に short URL case を追加する。

## 完了基準
- short URL with `si` queryから `video_id` が抽出できる。
- `POST /assets/youtubes` が short URLを受理し、canonical URLを返す。
- 関連 pytest が成功する。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/testing/assets_testing.md`

## 対応内容
- YouTube URL parsingを `urlsplit` ベースにし、`youtu.be/<video_id>?si=...` を明示対応した。
- 登録時に保存する `youtube_url` を `https://www.youtube.com/watch?v=<video_id>` に canonicalize した。
- Unit test と API integration test に短縮 URL case を追加した。

## 検証
- `poetry run pytest tests/unit_tests/assets/test_youtube_api_title.py tests/integration_tests/assets/test_asset_crud_endpoints.py::test_create_youtube_asset_accepts_short_url_with_share_query tests/integration_tests/assets/test_asset_crud_endpoints.py::test_create_youtube_asset_invalid_url --no-cov -q`
  - 5 passed, 1 skipped
- `poetry run python -m compileall -q src/fast_domain/assets`
- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - 306 passed, 1 skipped
- `poetry run e2e youtube`
  - `cp932` stdout encoding error during PostgreSQL bootstrap.
- `$env:PYTHONIOENCODING='utf-8'; poetry run e2e youtube`
  - server startup and admin login succeeded, but YouTube download runtime readiness returned `status=unavailable`.
- `$env:PYTHONIOENCODING='utf-8'; poetry run invoke fast-domain.info`
  - `[YouTube Downloads] Status: ok`, `yt-dlp` / `ffmpeg` / `ffprobe`: ok.

## 未検証リスク
Runtime API E2E の実 download flow は、E2E server の `/info` readiness が
`status=unavailable` を返したため未完了。通常 assets pytest では URL 解析、
API 登録、保存値の canonicalization まで確認済み。
