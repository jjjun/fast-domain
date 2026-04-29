# Issue: YouTube asset の yt-dlp ダウンロードタスク追加

## ステータス
- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 高
- **完了日**: 2026-04-29

## 問題説明

現在の YouTube asset は、YouTube URL / video_id / メタデータ / サムネイル同期を管理しているが、YouTube 動画本体をローカルに保存する仕組みはない。

現行実装で確認した事実:

- `AssetItemYoutubeModel` は `video_id`, `youtube_url`, `channel_name`, `duration_ms`, `thumbnail_*` を持つが、動画本体のダウンロード要求・状態・保存パスは持たない。
- `content_url` は `audio` / `video` / `image` の file-backed asset のみ `/media/assets/{id}` を返し、`youtube` は `null` のまま。
- YouTube asset 向けの既存タスクは `assets.youtube.sync-thumbnails` / `assets.youtube.sync-thumbnails-failed` のみ。
- サムネイルや link screenshot は detail model に保存パスと sync status を持ち、`/media/assets/{id}/thumbnail` や `/media/assets/{id}/screenshot` で親 asset の `visibility` に従って配信している。
- purge では YouTube サムネイルファイルを追加削除しているため、YouTube ダウンロードファイルも purge 対象に追加する必要がある。
- `pyproject.toml` には `yt-dlp` は未追加。`ffprobe` 設定は既にあるが、`yt-dlp` / `ffmpeg` / `ffprobe` の実行前提は未整理。

ユーザーが欲しい動作は、YouTube asset レコードにダウンロードフラグが立っている場合に専用タスクが `yt-dlp` で動画を取得し、保存パスを DB に保持し、ユーザーが保存済みファイルをダウンロードできるようにすること。形式は通常形式、音声のみ、映像のみ、音声と映像を分けて保存、を扱いたい。

## 期待される動作

- YouTube asset ごとに「ダウンロード対象か」と「希望形式」を保存できる。
- 専用 Invoke task がダウンロード対象の YouTube asset を処理する。
- 成功時は保存済みファイルの内部 storage path と取得日時、サイズ、status が保存される。
- レスポンスには内部 path ではなく、ダウンロード用 `content_url` 相当の URL だけが返る。
- ダウンロードファイル配信は親 YouTube asset の `visibility` に従う。
- 通常形式、音声のみ、映像のみ、音声/映像分離の各モードで保存先とレスポンスが破綻しない。
- soft delete ではファイルを残し、restore 後に再利用できる。
- purge ではサムネイルに加えてダウンロード済みファイルも物理削除する。
- 失敗時は failed status / attempted_at / retry_count / error message を保存し、failed retry task で再試行できる。

## 設計方針

### 1. YouTube asset detail に保持する

ダウンロードファイルは独立した `audio` / `video` asset として作らず、YouTube asset の付属ファイルとして扱う。

理由:

- サムネイルと同じく YouTube asset の派生物であり、別 asset にすると asset 間 FK / cleanup / 一覧表示 / 重複 identity の設計が複雑になる。
- ユーザーは「この YouTube asset の取得済みファイル」を欲しいので、親 asset の `visibility` と lifecycle に従うのが自然。
- `thumbnail_storage_path` / `screenshot_storage_path` と同じローカル保存パターンを再利用できる。

### 2. ダウンロード形式

最小の enum として以下を追加する。

- `normal`: 音声付き動画として保存する通常形式
- `audio_only`: 音声のみ保存
- `video_only`: 映像のみ保存
- `split_av`: 音声ファイルと映像ファイルを別々に保存

`yt-dlp` の format selector や postprocessor は固定値をコードに散らさず、`AssetConfig` のデフォルト設定として持たせる。実装時点の `yt-dlp` 公式 README では、音声抽出 `--extract-audio` は `ffmpeg` / `ffprobe` を必要とし、分離された音声/映像の merge にも `ffmpeg` が必要とされているため、runtime check と operator 向け docs に明記する。

### 3. 推奨 model 追加

`AssetItemYoutubeModel` に以下を追加する。

- `download_requested: bool`
- `download_mode: YoutubeDownloadMode`
- `download_status: YoutubeDownloadStatus`
- `download_storage_path: str | None`
- `download_audio_storage_path: str | None`
- `download_video_storage_path: str | None`
- `downloaded_at: datetime | None`
- `download_attempted_at: datetime | None`
- `download_retry_count: int`
- `download_disabled_at: datetime | None`
- `download_disabled_reason: str`
- `download_error: str`
- `download_size_bytes: int`
- `download_audio_size_bytes: int`
- `download_video_size_bytes: int`

`YoutubeDownloadStatus` の候補:

- `none`: 未取得
- `downloaded`: 取得済み
- `failed`: 取得失敗
- `manual`: 手動配置や将来の手動差し替え用。自動タスクは `force=False` では上書きしない。

`pending` は `download_requested=True and download_status=none` で表現し、既存 task の `mode="new"` と合わせる。

### 4. API / schema / serializer

作成・更新契約:

- `POST /assets/youtubes` に `download_requested` / `download_mode` を追加する。
- `PATCH /assets/items/{id}` は common editable fields に限定されているため、YouTube download 設定変更用に専用 endpoint を追加する。
  - 例: `PATCH /assets/youtubes/{id}/download`
  - 設定できる項目: `download_requested`, `download_mode`
  - `download_mode` 変更時は既存ファイルを即削除しない。再取得は task の `force=True` または status reset policy で明示する。

レスポンス追加:

- `download_requested`
- `download_mode`
- `download_status`
- `download_content_url`
- `download_audio_content_url`
- `download_video_content_url`
- `downloaded_at`
- `download_error`

内部 `*_storage_path` は API response に出さない。

### 5. Media delivery

YouTube download 用に media endpoint を追加する。

- `GET /media/assets/{item_id}/download`
- `GET /media/assets/{item_id}/download/audio`
- `GET /media/assets/{item_id}/download/video`

挙動:

- parent asset が `type=youtube` でない場合は 404。
- 対象 storage path がない場合は 404。
- `visibility` は既存 `_ensure_asset_media_access()` を使う。
- path 解決は既存 `_resolve_and_validate_file_path()` を使い、upload root 外の path を拒否する。
- ブラウザ再生用途ではなくユーザーのファイル取得用途なので、`Content-Disposition: attachment` を付ける。

### 6. Service / yt-dlp adapter

新規 service:

- `YoutubeDownloadService`

主な public method:

- `download_asset(asset_id, *, force=False)`
- `download_assets(mode="new", asset_ids=None, limit=None, force=False, retry_after_days=None, max_retries=None)`
- `download_assets_balanced(limit, *, force=False)` は必要性を見て追加。初期実装では download は高コストなので scheduled balanced をデフォルトにしない方がよい。

候補 selection:

- `new`: `download_requested=True`, `download_status=none`
- `failed`: `download_requested=True`, `download_status=failed` + shared failed retry policy
- `all`: `download_requested=True`, `download_status != manual`
- `stale`: 初期実装では不要。必要なら `downloaded_at` と config の stale threshold を追加してから対応する。

`yt-dlp` 呼び出しは adapter 境界を作る。

- 例: `YoutubeDownloadClient`
- production 実装だけが `yt_dlp` に依存する。
- unit test は fake adapter で保存結果を返す。
- shell 文字列ではなく structured options / argv list で URL や path を渡す。
- temp directory に出力して、完了後に `assets/youtube/` 配下へ atomic move する。
- 途中失敗時は temp directory を掃除し、既存成功ファイルは `force=True` の置換成功後まで消さない。

### 7. Config

`AssetConfig` に追加候補:

- `youtube_download_enabled: bool = False`
- `youtube_download_ytdlp_binary: str | None = None`
- `youtube_download_ffmpeg_binary: str = "ffmpeg"`
- `youtube_download_ffprobe_binary: str = "ffprobe"`
- `youtube_download_max_file_size_bytes: int | None`
- `youtube_download_timeout_seconds: int`
- `youtube_download_normal_format: str`
- `youtube_download_audio_format: str`
- `youtube_download_video_format: str`
- `youtube_download_audio_ext: str`
- `youtube_download_container: str | None`
- `youtube_download_stale_after_hours: int | None`

`youtube_download_enabled=False` をデフォルトにする。理由は、YouTube 本体の取得はサムネイルや link check より重く、外部ツール・利用規約・ストレージ消費・worker egress の運用判断が必要なため。

### 8. Invoke task

追加タスク:

- `assets.youtube.download`
- `assets.youtube.download-failed`

`assets.youtube.download`:

- `track=True`
- `api_enabled=True`
- default `mode="new"`
- `asset_ids="1,2,3"` 指定時は明示 asset のみ処理
- `limit` default は小さめ、例: `10`
- `force=False`
- `force=True` は明示 `asset_ids` の未 requested レコードと manual skip の上書きに使う
- default cron は付けない、または `youtube_download_enabled` と別に cron opt-in を設ける

`assets.youtube.download-failed`:

- `track=True`
- `api_enabled=False` でもよい
- `mode="failed"` 固定
- shared failed retry policy と同じ `retry_after_days`, `max_retries`, `force` を受ける

### 9. Purge / cleanup

`AssetPurgeService._delete_file_if_needed()` で YouTube download paths を削除する。

削除対象:

- `download_storage_path`
- `download_audio_storage_path`
- `download_video_storage_path`

同じ path が重複する場合に二重削除で失敗しないよう、set 化してから削除する。

### 10. runtime check / docs

`asset-runtime-check` または類似の確認に以下を追加する。

- `yt-dlp` import または binary 解決
- `ffmpeg` / `ffprobe` 解決
- `youtube_download_enabled=True` なのに依存が欠ける場合の warning/error

docs 更新:

- `docs/guides/assets/README.md`
- `docs/guides/assets/configuration.md`
- `docs/guides/assets/api_and_lifecycle.md`
- 必要なら `docs/guides/assets/youtube_download_guide.md` を新設

## 実装計画

1. `docs/guides/testing/README.md` と `docs/guides/testing/assets_testing.md` を再確認し、unit / integration の境界を決める。
2. `yt-dlp` 依存追加方針を決める。
   - Python package を dependency に追加するか、binary path 設定だけにするかを選ぶ。
   - どちらでも service は adapter 経由にする。
3. `AssetConfig` に YouTube download 設定を追加する。
4. `AssetItemYoutubeModel` に download fields / enum を追加し、Alembic migration を作る。
5. schema / serializer に download 設定と URL fields を追加する。
6. YouTube download 設定更新 endpoint を追加する。
7. media endpoint を追加し、visibility / path guard / attachment response を実装する。
8. `YoutubeDownloadClient` と `YoutubeDownloadService` を追加する。
9. `src/fast_domain/assets/tasks/assets/youtube.py` に `download` / `download_failed` task を追加する。
10. `AssetPurgeService` に download files の削除を追加する。
11. runtime check と docs を更新する。
12. tests を追加する。

## テスト計画

Unit Test:

- `YoutubeDownloadService` の candidate selection
- `download_requested=False` は処理されない
- `normal` / `audio_only` / `video_only` / `split_av` の保存 path 更新
- `manual` は `force=False` で skip
- 失敗時に `download_status=failed`, retry metadata, error message が更新される
- `download-failed` が shared retry policy を尊重する
- task wrapper が `asset_ids`, `mode`, `limit`, `force` を正しく service に渡す
- serializer が storage path を出さず content URL だけを出す
- purge service が download paths を削除する

Integration Test:

- `PATCH /assets/youtubes/{id}/download` の admin auth と payload validation
- `GET /media/assets/{id}/download*` の visibility 挙動
  - `public`: anonymous 200
  - `authenticated`: anonymous 401 / login 200
  - `admin`: regular 403 / admin 200
- path がない場合は 404
- YouTube asset 以外は 404

実 yt-dlp / network を使うテストは標準 test suite には入れない。adapter fake と一時ファイルで検証し、必要なら manual test として分離する。

## 完了基準

- [x] YouTube asset に download request / mode / status / paths / retry metadata が保存できる。
- [x] `assets.youtube.download` task が download flag の立ったレコードだけを処理する。
- [x] `assets.youtube.download-failed` task が failed retry policy を尊重する。
- [x] normal / audio_only / video_only / split_av の各モードで保存 path と response URL が正しく更新される。
- [x] `/media/assets/{id}/download*` から保存済みファイルを取得でき、親 asset の visibility が適用される。
- [x] API response に内部 storage path が出ない。
- [x] purge 時にダウンロード済みファイルが削除される。
- [x] `youtube_download_enabled=False` のデフォルトで不要な外部ツール実行が起きない。
- [x] unit / integration tests が追加され、標準テストで実 network / 実 YouTube download に依存しない。
- [x] assets guide / configuration / lifecycle docs が更新される。

## スコープ外

- playlist / channel 一括ダウンロード
- subtitles / chapters / metadata embedding の細かい UI
- cookie 認証が必要な動画の取得
- DRM / 有料コンテンツ / 権限のないコンテンツへの対応
- consumer project 固有の利用規約チェックや relation cleanup
- download file を別の generic `audio` / `video` asset として自動作成すること

## 注意点

- YouTube 動画本体の取得は利用規約・著作権・ストレージ消費の影響が大きいため、generic feature では operator が明示的に有効化した場合のみ動かす。
- `yt-dlp` は更新頻度が高い。実装時点で公式 README / changelog を確認し、format selector と依存バイナリ前提を再確認する。
- `ffmpeg` / `ffprobe` は Python package ではなく実行可能バイナリとして必要になる。
- worker で長時間実行されるため、timeout・limit・temp file cleanup・partial file 防止を必ず実装する。

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
- [Invoke Guide](../../guides/invoke/README.md)
- [Feature Declaration Guide](../../guides/feature/feature_declaration_guide.md)
- [yt-dlp README](https://github.com/yt-dlp/yt-dlp/blob/master/README.md)
