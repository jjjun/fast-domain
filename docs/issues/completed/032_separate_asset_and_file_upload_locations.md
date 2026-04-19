# Issue: #032 assets と通常ファイルアップロードの保存先分離とグループ指定対応

## ステータス
- **作成日**: 2026-03-20
- **完了日**: 2026-03-21
- **優先度**: 中
- **複雑度**: 高
- **進捗**: Completed

## 問題説明

現状の `fast-domain` では、通常のファイルアップロードと `assets` に登録されるファイルが、実質的に同じアップロード系ディレクトリ配下に保存される。

この構成には次の課題がある。

1. 通常ファイルアップロードは件数が増えやすく、asset ファイルと同居するとディレクトリ肥大化と運用上の見通し悪化を招く。
2. asset ファイルは DB レコードとライフサイクルが連動しており、通常アップロードと同じ感覚で削除すると破壊的になりやすい。
3. 複数ドメインで共通のアップロード論理グループを使いたいが、現状は「サービスクラス単位や任意グループ単位で保存先を切る」仕組みがない。

要望としては、たとえば `ani_wiki` / `ani_video` / `ani_dani` の 3 ドメインが、通常アップロードでも asset 登録でも共通して `anime` 配下を使えるようにしたい。

## 現状調査

### 実装前の論点整理

- `src/fast_domain/files/config.py`
  - `resolve_upload_path(data_path)` のデフォルトは `<data_path>/uploads`
  - `resolve_upload_general_path(data_path)` のデフォルトは `<upload_path>/general`
- `src/fast_domain/config.py`
  - 旧実装では `upload_path` と `upload_general_path` 前提だった

### 旧実装で問題だった点

- 通常アップロード
  - `src/fast_domain/files/routers.py`
  - `POST /files/upload` が `FileUploadService.upload_file(..., category=category)` を呼ぶ
- asset 作成
  - `src/fast_domain/assets/strategies/audio_strategy.py`
  - `src/fast_domain/assets/strategies/image_strategy.py`
  - `src/fast_domain/assets/strategies/video_strategy.py`
  - それぞれ `category="asset_audio"`, `asset_image`, `asset_video` を渡して同じ `upload_file()` を呼ぶ

### `category` ベース実装の限界

- `src/fast_domain/files/config.py`
  - `get_category_dir(..., category)` は `category` を使わず、常に `upload_general_path` を返す
- `src/fast_domain/files/service.py`
  - `get_upload_path()` は `category` に `/` が含まれない限り、常に同じディレクトリへ保存する
  - `category="asset_audio"` のような値ではサブディレクトリは作られない
  - そのため、通常アップロードと asset ファイルは実質的に同じ `general` 配下へ置かれる

補足:

- `category` は主に安全化ファイル名の prefix (`asset_audio_...`) に使われている
- `category="anime/asset_audio"` のように `/` を含めても、先頭要素はパスに使われず、`general/asset_audio/...` になる
- つまり「共通グループ名として `anime` を先頭に付ける」用途も現状では実現できない

### purge / verify も旧ルート前提だった

- `src/fast_domain/assets/services/asset_purge_service.py`
  - `storage_path` を `config.files.resolve_upload_path(...)` 起点で解決して削除する
- `src/fast_domain/assets/services/asset_verification_service.py`
  - `file_upload_service.get_base_upload_dir()` を起点に `storage_path` を解決する

このため、asset 専用ルートを導入する場合は、create だけでなく purge / verify / delete の解決方式も揃えて変更する必要がある。

### テストも単一 upload ルート前提だった

- `tests/integration_tests/assets/conftest.py`
  - `config.files.upload_path`
  - `config.files.upload_general_path`
  - のみを差し替えている
- `tests/unit_tests/test_config.py`
  - `upload_path` / `upload_general_path` のみを前提としている

## 期待される動作

### 期待仕様の方向性

1. 通常ファイルアップロードと asset ファイルは、ディレクトリレベルで明確に分離される
2. 保存先は feature 固定値ではなく、任意の論理グループ名を指定できる
3. 複数サービスクラスや複数ドメインが、同じ論理グループ名を共有できる
4. asset の purge / verify / restore / delete でも、正しいルートを一貫して解決できる
5. 既存の `storage_path` の表現と後方互換性の扱いが仕様化される

### 決定責務の方針

アップロード先の決定責務は 1 か所に集約する。

- 場所は `config_hook.py` またはその配下の設定モジュール
- サービス層は物理パスを組み立てない
- サービス層は `upload_kind` と `group` だけを指定する
- 共通 resolver が最終的な物理パスと保存用相対 path を決定する

### 保存先イメージ案

案 A:

```text
<upload_root>/
  files/
    anime/
    general/
  assets/
    anime/
    general/
```

この案では、feature 分離とグループ分離を同時に満たせる。

例:

- `ani_wiki` の通常アップロード: `<upload_root>/files/anime/...`
- `ani_video` の asset: `<upload_root>/assets/anime/...`
- `ani_dani` の通常アップロード: `<upload_root>/files/anime/...`

### サービス側の指定方針

サービスは「用途」を宣言する。

- asset 作成系: `upload_kind="asset"`
- 通常アップロード: `upload_kind="file"`
- `group` は `anime` などの論理単位

共通 resolver の解決例:

- `asset + anime -> uploads/assets/anime/...`
- `file + anime -> uploads/files/anime/...`
- `asset + general -> uploads/assets/general/...`

例外時のみ override を許可する。

- 通常はドメインごとの既定 group を使う
- 特殊ケースのみ呼び出し側で `group` を上書きする

### `storage_path` / 返却 path の表現方針

パス表現は用途を先頭セグメントに含める。

- 通常ファイルアップロード: `files/<group>/...`
- asset 登録ファイル: `assets/<group>/...`

例:

- 通常ファイル: `files/anime/poster.png`
- asset ファイル: `assets/anime/pv_001.mp4`

この方針により、DB 上の値や返却 path を見ただけで、そのファイルが通常 upload か asset 管理対象かを識別できる。

仕様メモ:

- 通常 upload API は `files/<group>/...` に保存する
- asset create は `assets/<group>/...` に保存する
- asset モデルの `storage_path` は常に `assets/...` 始まりで保存する
- 通常ファイル upload の返却 path も `files/...` 始まりに統一する

### ドメイン既定 group のイメージ

- `ani_video`: `anime`
- `ani_wiki`: `anime`
- `ani_dani`: `anime`
- `voicescript`: `voicescript`

この既定値は中央設定で宣言し、各サービスはそれを参照して使うことを基本とする。

## 仕様検討ポイント

1. グループ指定の責務をどこに置くか
   - 中央設定で既定 group を宣言し、サービスは通常それを参照する
   - 特殊ケースのみ呼び出し時 override を許可する
2. feature の分離粒度
   - `files` と `assets` の 2 系統で十分か
   - 将来的に voice / temp / generated なども見据えるか
3. `storage_path` の保存形式
   - `files/<group>/...` / `assets/<group>/...` 形式で upload root からの相対パスに統一する
   - asset の `storage_path` は常に `assets/...` を保存する
4. 既存データの移行方法
   - 既存 `general/...` をどう移行するか
   - `fast-domain` 側で旧 path 読み取り互換を持つか持たないか
5. 公開 URL / 配信ルート
   - `GET /files/{file_path}` の path 解決をどう変更するか
   - asset 専用の配信ポリシーを分けるか
6. 安全性
   - asset ファイルの誤削除防止のため、通常 upload API から asset 配下を触れないようにするか

## 避けるべき実装

1. サービス内に `"uploads/xxx"` をベタ書きする
2. `category` 文字列に暗黙ルールを埋め込む
3. `group` を都度手入力して、中央の統一ルールを持たない

## 設計原則

- サービスで決めるのは「意味」であり、物理パスではない
- サービス層が扱うのは `upload_kind` と `group` まで
- 物理保存先を決めるのは中央ポリシーと resolver
- この責務分離により、asset と非 asset の運用を同じ枠組みで整理する

## 既存データ移行方針

今回の変更では、`fast-domain` 側で旧 `storage_path` 形式との後方互換は持たない前提とする。

理由:

1. 移行対象ファイルは 50 件以下で、`mine-py` 側で十分に棚卸し・確認可能な規模である
2. `fast-domain` 側に dual-read や旧 path 解決ロジックを持ち込むと、path 解決・配信・purge・verify・テストが複雑化する
3. 一括移行前提であれば、互換コードを維持するコストに対して得られる効果が小さい

前提:

- 既存データの DB 更新と物理ファイル移動は `mine-py` 側で実施する
- `fast-domain` への切替時点で、対象データは新しい `storage_path` 形式へ移行済みであることを要求する
- `fast-domain` は新形式の `storage_path` のみをサポートする

移行作業の責務分担:

- `mine-py`
  - 既存 asset / file レコードの棚卸し
  - 旧 `storage_path` から新 `storage_path` への DB 更新
  - 実ファイルの物理移動
  - 移行結果の検証
- `fast-domain`
  - 新しい path 仕様の定義
  - 新仕様に基づく保存 / 配信 / purge / verify 実装

補足:

- 対象件数が少ないため、移行はスクリプト化を基本としつつ、最終確認は目視でも行う
- その代わり、`fast-domain` 側では旧 path の暫定読取りや移行期間用の分岐は実装しない

## 実装方針のたたき台

1. upload path 解決を文字列 category ベースから `upload_kind + group` ベースへ置き換える
2. `config_hook.py` または配下設定モジュールに、ドメイン既定 group と path policy を集約する
3. `FileConfig` または専用 resolver に、`file` / `asset` の物理ルート解決 API を追加する
4. `FileUploadService` は物理パスを組み立てず、`upload_kind` / `group` を resolver に渡すだけにする
5. asset create / purge / verify / 配信が同じ resolver を使うよう統一する
6. 特殊ケースだけ `group` override 可能にする
7. `mine-py` 側移行前提で、新 path 仕様のみをサポートする
8. unit / integration テストを追加して保存先分離とグループ共有を検証する

## 進捗更新（2026-03-21）

### 完了済み

1. upload path 解決を `upload_kind + group` ベースへ移行
   - `FileConfig` に `upload_file_path`, `upload_asset_path`, `default_group` を追加済み
   - `resolve_upload_kind_path`, `resolve_upload_group_path`, `build_relative_path` を追加済み
2. `FileUploadService.upload_file()` を新仕様へ移行
   - `category` ではなく `upload_kind` / `group` を受け取る
   - 保存相対 path は `files/<group>/...` / `assets/<group>/...`
3. 通常 upload API を更新
   - `POST /files/upload` は `group` を受け取る
   - 通常 upload は `files/<group>/...` に保存する
4. asset create 系を更新
   - image / video / audio strategies は `upload_kind="asset"` を使う
   - asset の `storage_path` は `assets/<group>/...` を保存する
5. path 解決責務を `config.files` に集約
   - サービス層は物理 path ではなく `upload_kind` / `group` を渡す形に整理済み
6. file serving の新 path 仕様を導入
   - `GET /files/{file_path}` は `uploads` 直下の相対 path を安全に解決する
7. テスト整備
   - unit / integration テストは新しい `files/...` / `assets/...` 形式へ更新済み
   - 保存先分離とグループ共有の主要回帰は実装済み
8. mine-py 側移行前提の方針を確定
   - fast-domain 側では旧 path 後方互換を持たない前提で整理済み

### 追加確認（2026-03-21）

Issue #033 の standalone runtime-check 導線を使って、`purge / verify` の成功系まで確認した。

1. verify 成功系
   - standalone SQLite に audio asset と実 WAV ファイルを投入
   - `poetry run python -m fast_domain.scripts.asset_runtime_check verify --asset-ids 1 --mode all`
   - `asset_id=1 status=verified`

2. purge 成功系
   - standalone SQLite に soft-delete 済み image asset と実ファイルを投入
   - `poetry run python -m fast_domain.scripts.asset_runtime_check purge --asset-id 2`
   - `status=purged`, `file_deleted=True`

3. 事後確認
   - verify 対象 asset は DB に残り、`verification_status=verified`
   - purge 対象 asset は DB から削除され、実ファイルも削除済み

### 最終判断

- 保存先分離そのものの設計と実装は完了
- `files/<group>/...` / `assets/<group>/...` 形式への移行方針も完了
- `purge / verify / file serving` の path 解決仕様は実装・確認済み
- この issue は完了

## 完了基準

- 通常アップロードと asset ファイルが異なるディレクトリツリーに保存される
  - 完了
- 任意の論理グループ名を共有できる API / config 方式がある
  - 完了
- `ani_wiki` / `ani_video` / `ani_dani` が `anime` グループを共有する例を仕様に落とし込めている
  - 完了
- サービスは `upload_kind` / `group` のみを宣言し、物理パスは中央 resolver が決める
  - 完了
- `storage_path` の保存形式が `files/<group>/...` / `assets/<group>/...` になっている
  - 完了
- asset の `storage_path` は `assets/...` を保存する
  - 完了
- `fast-domain` 側では後方互換を持たず `mine-py` 側で移行する方針になっている
  - 完了
- purge / verify / file serving の path 解決仕様が実装・確認されている
  - 完了
- 必要な実装タスクが分解されている
  - 完了

## 関連ドキュメント

- `docs/guides/assets/README.md`
- `docs/guides/assets/configuration.md`
- `docs/guides/config_hook.md`
- `docs/issues/completed/003_integrate_repom_config_with_fast_domain.md`
- `src/fast_domain/files/config.py`
- `src/fast_domain/files/service.py`
- `src/fast_domain/files/routers.py`
- `src/fast_domain/assets/services/asset_purge_service.py`
- `src/fast_domain/assets/services/asset_verification_service.py`
