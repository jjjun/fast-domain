# Issue: YouTube asset API download E2E check script

## ステータス
- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 中
- **完了日**: 2026-04-29

## 問題説明

YouTube asset の yt-dlp ダウンロード機能は、unit / integration test では DB・service・endpoint の境界を分けて検証している。一方で、実 runtime に近い形で以下の一連の流れを確認する手動検証導線がない。

1. API 経由で YouTube asset を登録する
2. API 経由で `assets.youtube.download` task を実行する
3. `normal` / `audio_only` / `video_only` / `split_av` の各 download mode で取得済み file URL が利用できることを確認する
4. API 経由の soft delete 後に asset / media が見えなくなることを確認する
5. purge retention を 0 日にした runtime で purge task を実行し、物理削除まで確認する

この確認は外部 YouTube、yt-dlp、ffmpeg、実サーバ、DB、認証 cookie / bearer の影響を受けるため、pytest ではなく runtime check に近い手動スクリプトとして扱うのが適切。

## 期待される動作

- `src/fast_domain/scripts` 配下に API 経由の YouTube download E2E check script を追加する。
- script は `python -m fast_domain.scripts...` で実行できる。
- script は admin login し、`GET /info` で YouTube download tool readiness を確認してから実行する。
- 各 download mode で task API を同期実行し、期待される media URL が `200` で bytes を返すことを確認する。
- 最後に API delete で soft delete を確認する。
- purge retention を 0 日にできる runtime 設定を用意し、`assets.purge` task API で物理削除を確認できる。

## 実装計画

1. `config_hook()` に `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` 環境変数 override を追加する。
2. `src/fast_domain/scripts` に YouTube download API E2E check script を追加する。
3. script は `httpx` を使い、base URL / admin credentials / YouTube URL / timeout / cleanup 方針を CLI 引数で受け取る。
4. docs / guide に実行例と注意点を追記する。
5. script helper の unit test を追加し、破壊的な実 YouTube download はテストでは mock / pure helper に留める。

## 完了基準

- `poetry run python -m fast_domain.scripts.youtube_asset_download_e2e --help` が動く。
- `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0` を設定した runtime で purge retention を 0 日にできる。
- script が API flow の各 step を明示的に検証し、失敗時に非 0 exit する。
- 関連 unit test が通る。

## 実装結果

- `src/fast_domain/scripts/youtube_asset_download_e2e.py` を追加。
- `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` による retention override を追加。
- `assets.purge` task に `asset_ids` / `retention_days` を追加し、作成した asset だけを安全に purge できるようにした。
- purge task は API 同期実行時に stdout から結果を読めるよう JSON を出力する。
- `docs/guides/assets/usage.md` と `docs/guides/assets/configuration.md` に実行導線を追記。
- script helper、config hook、assets task、purge task wiring のテストを追加・更新。

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Usage](../../guides/assets/usage.md)
- [Invoke API Guide](../../guides/invoke/api.md)
- [Auth Client Guide](../../guides/auth/client_guide.md)
