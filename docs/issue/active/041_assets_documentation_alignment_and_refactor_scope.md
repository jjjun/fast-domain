# Issue #041: assets ドキュメント整合性確認とリファクタリング範囲整理

## ステータス
- **作成日**: 2026-03-28
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（主要リファクタリング論点の初回実装完了）

## 背景

assets 機能には直近で修正が多く入っており、現行 guide と実装の乖離確認を優先して行った。

初回調査では、API・設定・verification・purge・sync ingestion の挙動自体には大きな乖離は見つからなかった。`tests/unit_tests/assets` と `tests/integration_tests/assets` も green で、現行契約は概ね維持されている。

その後、入口 guide の文字化け修復を行い、assets のリファクタリング方針について次の合意が得られた。

1. `voice` は generic core から段階的に外す
2. file-backed create は共通パイプライン化する
3. strategy の責務は型固有ロジックへ縮小する
4. `SyncAssetIngestionService` は入口責務に寄せ、下流処理は create pipeline と共有する
5. task / worker からの画像ダウンロード経由 ingestion についても guide を補強する

## 確認できた事実

### 1. 現状挙動に大きな破綻はない

- `src/fast_domain/assets/api/asset_routes.py` の公開 API は guide 記述と概ね一致
- `src/fast_domain/assets/config.py` と `src/fast_domain/config_hook.py` の有効化方針は `docs/guides/assets/configuration.md` と整合
- soft delete / restore / purge / verification / sync ingestion の主要挙動は tests で担保されている
- 実行確認:
  - `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - 結果: `131 passed, 1 skipped`

### 2. docs 修復は完了した

UTF-8 として正常に読めない状態だった入口文書を、現行実装に合わせて修復済み。

- `docs/guides/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/assets/usage.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/feature/README.md`
- `docs/guides/config_hook.md`

### 3. `voice` は generic core に残すより consumer project 側責務に寄せる方が自然

実装着手前は `voice` 型が model / serializer / purge 対象には残っていたが、generic HTTP create endpoint は存在しなかった。

`voice` が必要とする情報は、音声ファイル本体だけでなく次のような project-specific 情報を伴いやすい。

- provider
- external voice ID
- external generation ID
- source text / prompt
- generation parameters
- 話者やキャラクターの意味付け

このため、fast-domain 側は generic `audio` に留め、consumer project 側で `asset_items.id` に紐づく付随テーブルまたは中間テーブルを持つ方針で整理する。

### 4. `voice` 撤去の初回実装は完了した

実施内容:

- `AssetType` から `voice` を削除
- `AssetItemVoiceModel` と `VoiceStrategy` を削除
- serializer / response schema / purge 対象 / runtime check から `voice` を除去
- OpenAPI の enum 期待値と test loader を更新

検証:

- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
- 結果: `131 passed, 1 skipped`

## 現在の合意事項

### 1. `voice` を generic core から段階的に外す

方針:

- fast-domain は generic `audio` を提供する
- consumer project 側で project-specific な voice 拡張テーブルを持つ
- 紐付け先は `asset_item_audio.id` ではなく `asset_items.id` を優先する
- `voice` の provider 依存 metadata や業務意味付けは fast-domain に持ち込まない

移行用の補助資料:

- `docs/guides/tmp/voice_asset_consumer_migration_instructions.md`
- `docs/guides/tmp/project_specific_voice_asset_extension.md`

### 2. file-backed create を共通パイプライン化する

対象:

- `audio`
- `video`
- `image`

現状は各 strategy に次の処理が重複している。

- title fallback
- identity 計算
- duplicate check
- upload
- `AssetItemModel` 作成
- rollback cleanup

これらを service 層または専用 pipeline に集約する。

### 3. strategy の責務を縮小する

strategy は次に寄せる。

- 型固有 validation
- 型固有 detail model の構築
- 型固有 metadata / verification 初期値の定義

逆に、共通化する責務:

- upload
- persist
- commit / rollback cleanup
- file-backed create の共通 orchestration

### 4. `SyncAssetIngestionService` の責務境界を整理する

今後は `SyncAssetIngestionService` を次の責務に寄せる。

- URL から bytes を得る
- create-or-link policy を決める
- task / worker / CLI の入口として振る舞う

一方で、下流の identity / upload / persist は file-backed create pipeline と共有する。

### 5. docs 追加が必要

特に補強すべき対象:

- task / worker からの画像ダウンロード経由 ingestion
- consumer project 側での project-specific voice 拡張
- `voice` 廃止に伴う移行手順

### 6. file-backed create 共通 pipeline の初回実装が入った

実施内容:

- `AssetCreateService` に file-backed create pipeline を追加
- `audio` / `video` / `image` の strategy から upload / identity / persist / cleanup の重複を削減
- strategy は主に型固有 validation、前処理、detail model 構築へ寄せた

現時点の境界:

- `AssetCreateService`
  - title fallback
  - identity 計算
  - duplicate check
  - upload
  - persist
  - rollback cleanup
- 各 strategy
  - 型固有 validation
  - 必要な create 前処理
  - 必要な create 後チェック
  - detail model 構築

検証:

- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
- 結果: `131 passed, 1 skipped`

### 7. `SyncAssetIngestionService` の内部責務整理を完了した

実施内容:

- create-or-link の入口責務を `SyncAssetIngestionService` に残した
- image 作成処理を
  - create 前準備
  - duplicate 判定
  - 新規 asset 永続化
  の段階へ分離した
- image validation と detail model 構築は `ImageStrategy` に揃えた

現時点の境界:

- `SyncAssetIngestionService`
  - task / worker / CLI 入口
  - URL ダウンロード
  - duplicate policy
- 下流 image create
  - prepared data 作成
  - detail model 構築
  - persistence

検証:

- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
- 結果: `131 passed, 1 skipped`

## 問題説明

assets 機能は現時点で壊れてはいないが、今後の安全なリファクタリングや機能追加に向けて、generic core と consumer project の責務境界を明確にし直す必要がある。

特に `voice` は generic asset として固定仕様化するより、consumer project 側で voice 生成文脈を持つ設計に寄せた方が一貫性が高い。

## 期待される状態

- assets 関連 guide が UTF-8 で正常に読める
- `voice` の位置付けが明確になり、consumer project での持ち方が整理される
- file-backed create が共通パイプラインとして整理される
- strategy が型固有ロジックに集中する
- sync ingestion と HTTP create が共有できる責務境界が明確になる

## 実装計画案

1. `voice` 廃止方針と consumer project 側移行ガイドを整備する
2. `voice` を generic core から外す段階的移行計画を作る
3. file-backed create pipeline の責務一覧を作る
4. `audio` / `video` / `image` の create 実装を pipeline へ寄せる
5. `SyncAssetIngestionService` の下流処理を pipeline 共有へ寄せる
6. task / worker ingestion guide を追加または拡張する

## 完了基準

- [x] 入口 guide の文字化けが修復される
- [x] assets guide の主要説明が現行 API / config / lifecycle / testing と一致する
- [x] `voice` を generic core から外す方針が合意される
- [x] consumer project 向け移行メモが追加される
- [x] `voice` 撤去の段階的実装計画が固まる
- [x] `voice` の初回撤去実装が完了する
- [x] file-backed create 共通パイプラインの初回設計と実装が入る
- [x] strategy の責務縮小案がコード構成レベルで初回反映される
- [x] `SyncAssetIngestionService` との責務境界が文書化される

## 関連ドキュメント

- `docs/guides/README.md`
- `docs/guides/assets/README.md`
- `docs/guides/assets/configuration.md`
- `docs/guides/assets/usage.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/testing/assets_testing.md`
- `docs/guides/tmp/voice_asset_consumer_migration_instructions.md`
- `docs/guides/tmp/project_specific_voice_asset_extension.md`
- `src/fast_domain/assets/api/asset_routes.py`
- `src/fast_domain/assets/services/asset_create_service.py`
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `src/fast_domain/assets/strategies/`
