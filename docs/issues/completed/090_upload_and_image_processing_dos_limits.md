# Issue 090: アップロードと画像処理の DoS 耐性を強化する

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 中
- **複雑度**: 中

## 実装結果

- `FileUploadService.save_file()` を chunk 読み込み・chunk 書き込みに変更し、`max_file_size` 超過時は読み込み中に中断するようにした。
- サイズ超過や保存失敗時に途中まで書いたファイルを削除するようにした。
- 画像検証 helper `fast_domain.assets.services.image_validation.validate_image_bytes()` を追加した。
- thumbnail / screenshot upload、同期 asset ingestion、YouTube thumbnail sync、image strategy で同じ画像検証 helper を使うようにした。
- `config.assets.image_max_pixels` を追加し、巨大 dimension / decompression bomb 相当の画像を共通ポリシーで拒否できるようにした。
- `docs/guides/files/README.md` と `docs/guides/assets/configuration.md` に本番運用時の upload / image validation 設定を追記した。

## 検証

- `poetry run pytest tests/unit_tests/test_file_upload_service.py tests/unit_tests/assets/test_image_validation.py tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/integration_tests/test_file_upload_routes.py tests/integration_tests/assets/test_image_asset_creation.py -q`
- `git diff --check`

## 問題説明

ファイルアップロードと画像検証の一部処理が、request body や画像全体をメモリへ読み込んでからサイズ判定していた。Admin-only endpoint を含むものの、本番運用では誤操作、認証済みアカウントの悪用、大きなファイル投入による memory pressure を想定しておく必要があった。

確認した実装:

- `src/fast_domain/files/service.py` で `await file.read()` により全体を読み込んでいた。
- `src/fast_domain/files/service.py` で読み込み後に `max_file_size` を判定していた。
- `src/fast_domain/assets/api/routes.py` の thumbnail / screenshot upload が全体読み込み後に `Image.open(BytesIO(...))` を使っていた。
- downloaded image / YouTube thumbnail / image strategy 側の画像検証ポリシーが統一されていなかった。

## 影響

- `max_file_size` 超過ファイルでも、判定前にメモリへ読み込まれる。
- Pillow の decompression bomb / 巨大 dimension 画像に対する統一ポリシーが不明確。
- upload 経路と ingestion 経路で画像検証の挙動がずれる可能性がある。

## 完了基準

- `max_file_size` を超える upload が大量メモリ確保前に拒否される。
- 画像 pixel 数の上限が guide と設定に記載される。
- thumbnail / screenshot / image ingestion の validation が同じ安全基準を使う。
- 既存 assets integration tests が通る。

## 関連ドキュメント

- [Files Guide](../../guides/files/README.md)
- [Assets Guide](../../guides/assets/README.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
