# Issue: YouTube asset download API のリファクタリング候補棚卸し

## ステータス

- **作成日**: 2026-04-30
- **優先度**: 中
- **複雑度**: 中
- **対象**: `src/fast_domain/assets/api/routes.py`, `src/fast_domain/assets/services/youtube_download_service.py`, `src/fast_domain/invoke/service.py`

## 背景

`#099` で yt-dlp による download task が、`#100` `#104` `#105` で API
経由の download 要求 / lifecycle / 並列 enqueue が追加された。

API 側 (`POST /assets/youtubes/{item_id}/download-request`,
`PATCH /assets/youtubes/{item_id}/download`,
`GET /media/assets/{item_id}/download[/audio|/video]`) と
`YoutubeDownloadService` / `YoutubeDlpDownloadClient` を改めて読み直したところ、
重複・パフォーマンス・セキュリティ・状態整合の観点でリファクタリング候補が複数見つかった。
各論点を一度に直すのではなく、優先度ごとに分けて段階的に対応するための棚卸し issue。

実装事実は `docs/guides/assets/api_and_lifecycle.md` と
`docs/guides/assets/configuration.md` を起点に確認すること。

## 観点別の候補

### A. セキュリティ / 入力バリデーション

1. **yt-dlp argv の `--` 区切り欠落**
   - `YoutubeDlpDownloadClient._run_single` / `_run_audio` は `youtube_url` を
     コマンド末尾に `command.append(youtube_url)` で足している。
     現状は create 時に `YoutubeStrategy._extract_video_id` で URL 形式を
     強く検証しているため安全だが、防御 in depth として
     `command.extend(["--", youtube_url])` を入れたい。
     URL を後から更新する経路 (今後の追加機能) を含む regression を防ぐ意図。
2. **yt-dlp 側の `--max-filesize` 未指定**
   - `youtube_download_max_file_size_bytes` はダウンロード後に `path.stat().st_size`
     で検査している。yt-dlp 側にも `--max-filesize` を渡し、ダウンロード途中で
     早期に打ち切るようにしたい。長時間動画を最後まで取得してから弾くのを避ける。
3. **`download_error` の長さ未制限**
   - `_run_and_find_output` の stderr が `RuntimeError` 経由で
     `youtube.download_error: Text` にそのまま保存され、API レスポンスに含まれる。
     yt-dlp の stderr は内部パスや実行環境情報を含むことがある。
     固定長 (例: 2KB) で truncate し、ASCII 制御文字をフィルタする helper にまとめる。
4. **`enqueue_invoke_task_allowing_duplicate_task_log` の利用箇所制御**
   - 現状は呼び出し側の自己申告で `check_duplicate=False` になる。
     非 item-scoped task に誤用すると task API の重複防止契約を壊す。
     `@task(item_scoped=True)` のような flag を追加し、
     duplicate-allowed enqueue は flag 必須にしたい。

### B. 状態整合 / lifecycle

5. **`request_youtube_download` のスタック状態**
   - 「`download_status=queued` で commit → ARQ へ enqueue → 失敗時に FAILED へ書き戻す」
     という二段 commit 構造。
     API server がコミットと enqueue の間で死ぬと、ARQ ジョブがないのに
     `queued` のまま残る asset が発生し、recovery 経路がない。
     - 案 1: enqueue 成功後に 1 トランザクションでまとめる
       (失敗時は何も書かないので待機側が再リトライしやすい)。
     - 案 2: `download_started_at` 経過で `queued` のまま放置されたものを
       failed に戻す reaper task / cron を追加する。
6. **API 経由の `force=True` で MANUAL 状態を上書きする**
   - API の enqueue は常に `force=True`。
     worker `_download_model` は `force=True` のとき
     `download_status == MANUAL` を無視して download する。
     MANUAL は「自動処理から opt-out」という意味なので、
     API 経由の明示要求であっても以下のいずれかに整理したい:
     - download-request で `MANUAL` を弾く (409 を返す)
     - `force=True` を `force=False` に変えて MANUAL は worker 側で skip させる
     - MANUAL を解除する明示 API を別途用意する
7. **PATCH `/youtubes/{id}/download` は queued ジョブをキャンセルしない**
   - `download_requested=False` に戻しても enqueue 済みジョブは `force=True` で
     実行され、`download_status` を上書きする。
     PATCH 側で `queued` のときは ARQ job を abort するか、
     その仕様を `assets/api_and_lifecycle.md` に明記したい。
8. **`downloaded_at` と `download_finished_at` の重複**
   - 成功時に同じタイムスタンプを 2 つの列に入れている。serializer も両方公開する。
     片方を deprecate する (内部用と公開用を分けるか、片方に寄せる) 方針を整理したい。

### C. 重複コード / 構造

9. **YouTube asset を 404 で fetch するイディオムの重複**
   - `update_youtube_download_settings`, `request_youtube_download`,
     `_mark_youtube_download_enqueue_failed`, `_serve_youtube_download_file`,
     `serve_asset_thumbnail` で
     「`get_asset_by_id(item_id, type_detail_load_options(YOUTUBE))` →
       `asset is None or asset.type != YOUTUBE or not asset.youtube` →
       404」
     を毎回書いている。
     `get_youtube_asset_or_404(service, item_id, *, with_full_options=False)` のような
     helper にまとめる。
10. **`request_youtube_download` の三度フェッチ**
   - 初回 fetch (state 更新用), `await session.refresh(asset.youtube)` 後の更新,
     最後にレスポンス用 `detail_load_options()` で再 fetch。
     初回から `detail_load_options()` で取得すれば最後の re-fetch が省ける。
11. **3 つの download serve endpoint**
   - `serve_youtube_download` / `_audio` / `_video` は
     `storage_path_attr` 以外同一。
     route を 1 本にし、`{kind}` (combined / audio / video) を path 変数で切り替える
     構成も検討する (URL 互換性は serializer 側を維持すれば吸収可能)。
12. **`_run_audio` と `_run_single` のコマンド構築重複**
   - 両者で `--no-playlist` `-f` `-o` を別々に組み立てている。
     共通の `_build_ytdlp_command(*, format_selector, output_template, extra_args)` に
     寄せると追加オプション (`--max-filesize`, proxy 設定など) を一箇所で扱える。

### D. パフォーマンス / 軽微

13. **`_mark_youtube_download_enqueue_failed` での再 fetch**
   - 直前にロード済みの `asset` を引数で渡せば追加クエリを省ける。
14. **`download_arq_job_id` を `""` に正規化**
   - column は `Optional[str]`。serializer / API では空文字を返している。
     None と "" の使い分けが曖昧。`None` 寄せに統一する。
15. **`_serve_youtube_download_file` の `media_type="application/octet-stream"`**
   - ブラウザ inline 再生を阻害する。video/audio の `mp4` / `webm` を
     正しい MIME で返すかは UX 要件に応じて決める。
     現仕様の意図を docs に明記するか、`Content-Disposition: attachment` 専用 endpoint を
     別ルートとして切り出す。

## 期待される動作

- 上の論点が、次のいずれかの状態に整理されている:
  - 実装で解消されている (compat 配慮の上で)
  - guide / docs に「現仕様」として明記されている
  - 別 issue に分割されて active に残っている

## 実装計画

優先度の高いものから順に小さい PR で対応する。
- 第一弾 (security 系): A1, A2, A3
- 第二弾 (lifecycle 整理): B5, B6, B7, B8 のうち合意できたもの
- 第三弾 (構造リファクタ): C9, C10, C11, C12
- 残り (UX / 軽微): D13, D14, D15

各弾ごとに `docs/guides/assets/api_and_lifecycle.md` を更新し、
runtime E2E (`poetry run python -m fast_domain.scripts.youtube_asset_download_e2e`)
と `tests/{unit_tests,integration_tests}/assets` を回す。

## 完了基準

- 上の各論点が「実装」「docs に明記」「別 issue 化」のいずれかで決着している
- assets 系 unit / integration test が引き続き通る
- runtime E2E (YouTube download) が通る、または未実行理由が記録されている

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [#099: YouTube asset の yt-dlp ダウンロードタスク追加](../completed/099_youtube_asset_download_task.md)
- [#100: YouTube asset API download E2E check script](../completed/100_youtube_asset_api_download_e2e_script.md)
- [#104: YouTube download request lifecycle status](../completed/104_youtube_download_request_lifecycle_status.md)
- [#105: YouTube download request parallel enqueue](../completed/105_youtube_download_request_parallel_enqueue.md)
