# Issue: Video asset verification API E2E check script

## ステータス
- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 中
- **完了日**: 2026-04-29

## 背景

mine-js-monorepo 側の Issue #030 Server Verification Checklist で、実サーバに対する動画 asset metadata verification の確認要望が整理された。

チェックリストの主題は以下である。

1. `POST /assets/videos` で `fps` / `codec` を省略しても作成できること
2. 実ファイルを保存し、server-side `ffprobe` によって `width` / `height` / `fps` / `duration_ms` / `codec` が測定されること
3. client 提供値が不正確な場合、verification 後に DB 値が server-measured 値へ更新されること
4. ARQ worker 有効時は background verification が進み、無効時は `pending` のまま残ること
5. audio / image upload が退行していないこと
6. 現行契約通り、generic video upload は `.mp4` のみ受け入れること

これは mine-py 固有のドメイン仕様ではなく、`fast_domain.assets` の generic asset API / verification service / task wiring の契約確認である。そのため、中核となる runtime check は fast-domain 側に置き、mine-py ではその check を mine-py runtime に向けて実行する薄い確認に留めるのがよい。

## 現状調査

fast-domain 側には次の実装・資料が存在する。

- `docs/guides/assets/upload_field_resolution.md`
  - `POST /assets/videos`
  - `verification_status="pending"`
  - `.mp4` のみ許可
  - background verification で `width` / `height` / `fps` / `duration_ms` / `codec` を再計測
  - ARQ disabled 時は自動 follow-up しない
- `src/fast_domain/assets/services/asset_verification_service.py`
  - audio / video を verification 対象とする
  - video は `ffprobe` の JSON から `width` / `height` / `fps` / `duration_ms` / `codec` を抽出する
  - client metadata と server-measured metadata の差分により `verified` / `mismatch` / `verification_failed` を設定する
- `tests/integration_tests/assets/test_asset_crud_endpoints.py`
  - fake bytes による `/assets/videos` create contract を確認している
  - non-mp4 rejection を確認している
- `tests/integration_tests/assets/test_asset_verification.py`
  - verifier を mock した verification task / DB update を確認している
- `src/fast_domain/assets/manual_tests/asset_runtime_check.py`
  - DB/service 直叩きの runtime helper はある
  - ただし real API upload から task API / media / purge まで通す用途ではない
- `src/fast_domain/scripts/youtube_asset_download_e2e.py`
  - running API server に対する手動 E2E script の前例がある

不足しているのは、実サーバに対して multipart upload を行い、実 `ffprobe` と task API / ARQ の挙動を確認する専用スクリプトである。

## 期待される動作

`src/fast_domain/scripts` 配下に、実 API server に対して video asset verification の runtime E2E check を行うスクリプトを追加する。

想定名:

```text
src/fast_domain/scripts/video_asset_verification_e2e.py
```

この script は pytest の代替ではなく、YouTube download E2E script と同じく runtime / environment dependent な手動検証として扱う。

## 実装方針

### 1. API E2E script を追加する

`httpx` で running API server に接続し、以下を順に確認する。

1. `/auth/login` で admin login
2. `/info` または dedicated runtime info で assets / ffprobe readiness を確認
3. mp4 fixture を `POST /assets/videos` に upload
4. create response が `verification_status="pending"` であることを確認
5. task API 経由で `assets.verify` を sync 実行する
6. `GET /assets/items/{id}` で final metadata を確認
7. `GET /media/assets/{id}` で media endpoint が bytes を返すことを確認
8. `DELETE /assets/items/{id}` で soft delete
9. `assets.purge` を `asset_ids=<id>, retention_days=0` で実行し、物理削除まで確認

ARQ worker の自動実行を前提にした確認は環境差が大きいため、初期実装では task API sync 実行を標準にする。必要に応じて `--wait-background` のような option で ARQ background 完了待ちを追加する。

### 2. チェックケースを CLI option で選べるようにする

初期対応ケース:

- `--case omitted-video`
  - `fps` / `codec` を送らずに mp4 upload
  - final metadata に `fps` / `codec` が入ることを確認
- `--case wrong-video`
  - `fps=1`, `codec=incorrect-codec` などを送る
  - final metadata が server-measured 値へ更新されることを確認
  - status は `mismatch` を許容する
- `--case audio-image`
  - audio / image upload の基本疎通確認
- `--case unsupported-video`
  - webm / mov が非成功になることを確認
- `--case all`
  - 上記を順に実行

### 3. fixture の扱いを決める

実ファイルを使う必要があるため、次のどちらかを採用する。

推奨:

- script は `--fixture-dir` を受け取る
- default は fast-domain 内の小さな fixture directory を参照する
- fixture が存在しない場合は、エラーで不足ファイル名を明示する

候補 directory:

```text
docs/guides/assets/video_verification/test_assets/
```

必要ファイル:

- `video_mp4_cfr30_h264_aac.mp4`
- `video_mp4_mixedfps_concat.mp4`
- `audio_mp3_sample.mp3`
- `image_png_sample.png`
- `video_webm_vp9.webm`
- `video_mov_prores.mov`

ファイルサイズは repository に置ける最小サイズに抑える。大きいファイルが必要な場合は、fixture 生成 script を別途用意する。

### 4. ARQ disabled case の扱い

ARQ disabled の確認は server 起動条件を変える必要があり、単一 script で安全に自動化しにくい。

初期実装では以下のどちらかに留める。

- `--expect-pending-without-task`
  - upload 後、task を実行せず一定時間待ち、status が `pending` のままであることを確認する
- docs に manual case として残す

ARQ worker 有効時の background 実行確認は mine-py runtime でも必要になるため、fast-domain script は task API sync を標準にし、mine-py 側では worker 起動込みの運用確認を別途行う。

### 5. cleanup を堅くする

E2E script は失敗時にも作成済み asset を cleanup する。

- 通常失敗時:
  - soft delete
  - purge retention 0 で purge
- `--keep-on-failure` 指定時:
  - 調査用に asset を残す

YouTube E2E script と同じく、重複 identity が次回実行を妨げないようにする。

### 6. テストを追加する

実ファイル upload / ffprobe は runtime check に留める。

pytest では script helper を中心に確認する。

- CLI option parse
- multipart form field assembly
- final metadata assertion
- allowed status 判定
- cleanup flow
- purge result parsing

## 完了基準

- `src/fast_domain/scripts/video_asset_verification_e2e.py` が追加される
- `poetry run python -m fast_domain.scripts.video_asset_verification_e2e --help` が成功する
- fixture directory または fixture 生成方針が docs に明記される
- 少なくとも `omitted-video`, `wrong-video`, `unsupported-video` の runtime check が実行可能である
- script が作成 asset を soft delete / purge できる
- script helper の unit test が追加される
- `docs/guides/assets/usage.md` または `docs/guides/testing/assets_testing.md` に実行手順が追記される

## 実装結果

- `src/fast_domain/scripts/video_asset_verification_e2e.py` を追加した。
- default case は `omitted-video`, `wrong-video`, `unsupported-video` とした。
- `--cases all` で `mixed-video` と `audio-image` も含めて実行できるようにした。
- `--fixture-dir` を指定できるようにし、未指定時は `data_path/e2e_fixtures/video_verification` を使うようにした。
- fixture が不足している場合、`ffmpeg` で最小の MP4 / MP3 / PNG fixture を生成し、unsupported 形式は拡張子 reject 用の小さなファイルを生成するようにした。
- 各 case 後に作成 asset を soft delete / purge し、同じ fixture の `content_hash` 一意制約が次の case を妨げないようにした。
- `tests/unit_tests/test_video_asset_verification_e2e_script.py` を追加した。
- `docs/guides/assets/usage.md` と `docs/guides/testing/assets_testing.md` に実行手順を追記した。

## 検証結果

- `poetry run python -m fast_domain.scripts.video_asset_verification_e2e --help` -> passed
- `poetry run python -m fast_domain.scripts.video_asset_verification_e2e` -> passed
- `poetry run python -m fast_domain.scripts.video_asset_verification_e2e --cases all` -> passed
- `poetry run pytest tests/unit_tests/test_video_asset_verification_e2e_script.py tests/unit_tests/test_youtube_asset_download_e2e_script.py tests/integration_tests/assets/test_asset_verification.py tests/integration_tests/assets/test_asset_crud_endpoints.py --no-cov` -> 36 passed

## mine-py 側との責務分担

fast-domain 側:

- generic `/assets/videos` の API contract
- ffprobe による metadata verification
- task API sync 実行
- media delivery / soft delete / purge の generic flow
- runtime E2E script 本体

mine-py 側:

- mine-py の `config_hook` で assets / arq / ffprobe / upload path が有効化されていること
- mine-py の migration chain が fast-domain asset schema と一致していること
- mine-py server に対して fast-domain script を実行できること
- mine-py 固有 endpoint / dashboard / proxy 経由で同じ contract に正しく接続できること

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Upload Field Resolution](../../guides/assets/upload_field_resolution.md)
- [Assets Testing Guide](../../guides/testing/assets_testing.md)
- [YouTube asset API download E2E check script](../completed/100_youtube_asset_api_download_e2e_script.md)
- `C:/Users/jj/Desktop/workspace_main/projects/mine-js-monorepo/docs/guides/tmp/issue030_server_verification_checklist.md`
