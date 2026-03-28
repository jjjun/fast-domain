# Issue #041: assets ドキュメント整合性確認とリファクタリング範囲整理

## ステータス
- **作成日**: 2026-03-28
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（調査完了、実施方針待ち）

## 背景

assets 機能には直近で修正が多く入っており、現行 guide と実装の乖離確認を優先して行った。

今回の調査では、API・設定・verification・purge・sync ingestion の挙動自体には大きな乖離は見つからなかった。`tests/unit_tests/assets` と `tests/integration_tests/assets` も green で、現行契約は概ね維持されている。

一方で、次の 2 点は明確な改善対象だった。

1. guide の一部が文字化けしており、guide-first 運用を阻害している
2. assets の create 系実装が戦略クラス、作成 service、sync ingestion service に分散しており、今後の保守・拡張コストが高い

## 確認できた事実

### 1. 挙動面の大きな乖離は現時点では見つかっていない

- `src/fast_domain/assets/api/asset_routes.py` の公開 API は guide 記述と概ね一致
- `src/fast_domain/assets/config.py` と `src/fast_domain/config_hook.py` の有効化方針は `docs/guides/assets/configuration.md` と整合
- soft delete / restore / purge / verification / sync ingestion の主要挙動は tests で担保されている
- 実行確認:
  - `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - 結果: `131 passed, 1 skipped`

### 2. ドキュメントの可読性に問題がある

以下は UTF-8 として読めず、内容確認の入口として機能していない。

- `docs/guides/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/assets/usage.md`
- `docs/guides/assets/api_and_lifecycle.md`

assets の英語パートだけを追えば現状把握は可能だが、日本語説明の多くが崩れているため、仕様確認コストが高い。

### 3. create 系の責務が分散している

現状の create 系ロジックは次のように分かれている。

- API 層: multipart / JSON の入力解決
- `AssetCreateService`: strategy 呼び出しと verification enqueue
- 各 strategy: title fallback、identity、upload、model 永続化、rollback cleanup
- `SyncAssetIngestionService`: image 専用の別 create-or-link 実装

特に file-backed assets（audio/video/image）で似た処理が各 strategy に重複しており、sync ingestion 側でも近い責務を再実装している。

この状態だと、今後 `voice` の扱い見直し、file-backed type の追加、ingestion 経路追加、verification 仕様変更を行う際に修正点が分散しやすい。

## 問題説明

assets 機能は現時点で壊れてはいないが、ドキュメント入口の破損と create 系責務の分散により、今後の安全なリファクタリングや機能追加がやりにくい。

特に guide-first を前提にするこのリポジトリでは、guide の文字化けは運用上の実害がある。

## 期待される状態

- assets 関連 guide が UTF-8 で正常に読める
- guide の主要説明が現行コードと一対一で対応する
- create 系処理が共通パイプラインとして整理され、strategy は asset type 固有責務に寄せられる
- sync ingestion と HTTP create が共有できる責務境界が明確になる

## 実装計画案

1. 文字化けしている guide を UTF-8 で再整備し、assets の入口文書を復旧する
2. assets create フローを棚卸しし、共通化可能な責務を分類する
3. file-backed create 共通処理を service 層または専用 pipeline に抽出する
4. sync ingestion service が共有すべき処理と専用の create-or-link ポリシーを分離する
5. 必要なら `voice` の generic core 上の位置付けを再定義する

## 完了基準

- [ ] `docs/guides/README.md` と assets 関連 guide が文字化けなく読める
- [ ] assets guide の説明が現行 API / config / lifecycle / testing と一致する
- [ ] create 系責務の分割案が文書化される
- [ ] 少なくとも file-backed create の共通化方針が決まり、実装着手できる状態になる

## 関連ドキュメント

- `docs/guides/README.md`
- `docs/guides/assets/README.md`
- `docs/guides/assets/configuration.md`
- `docs/guides/assets/usage.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/testing/assets_testing.md`
- `src/fast_domain/assets/api/asset_routes.py`
- `src/fast_domain/assets/services/asset_create_service.py`
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `src/fast_domain/assets/strategies/`
