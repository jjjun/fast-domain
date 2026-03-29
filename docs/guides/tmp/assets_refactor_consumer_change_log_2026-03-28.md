# Assets Refactor Consumer Change Log (2026-03-28)

この文書は、fast-domain を利用している consumer project へ通知するための変更ログです。

## 今回の変更

### 1. `voice` を generic assets core から撤去

影響:

- generic `voice` asset は使えません
- consumer project 側で `audio + project-specific voice extension` へ移行してください

参照:

- `docs/guides/tmp/voice_asset_consumer_migration_instructions.md`
- `docs/guides/tmp/project_specific_voice_asset_extension.md`

### 2. file-backed create の内部実装を共通 pipeline に整理

対象:

- `audio`
- `video`
- `image`

影響:

- 外部 API の使い方は基本的に変わりません
- internal 実装として、title fallback / identity / upload / persist / cleanup を共通化しました

参照:

- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/assets/README.md`

### 3. strategy の責務を縮小

影響:

- strategy は型固有 validation、前処理、detail model 構築に寄せています
- consumer project 側で strategy 拡張をしている場合は、責務の置き場所を再確認してください

参照:

- `docs/issue/completed/047_assets_documentation_alignment_and_refactor_scope.md`

### 4. `SyncAssetIngestionService` の責務境界を整理

影響:

- sync ingestion service は task / worker / CLI 入口と create-or-link policy を担当します
- image の validation や detail model 構築は image strategy に揃えました
- task から画像をダウンロードして asset 登録する処理を使っている project は、関連 docs を確認してください

参照:

- `docs/guides/assets/README.md`
- `docs/guides/assets/usage.md`

## consumer project 側で確認すべき項目

1. `voice` を generic asset として参照している箇所が残っていないか
2. project-specific voice table の schema が決まっているか
3. purge / cleanup 時に relation policy が定義されているか
4. task / worker から image ingestion を使っている場合、前提 docs と責務境界を理解しているか

## 資料の入口

- `docs/guides/tmp/assets_refactor_docs_index.md`

Last updated: 2026-03-28
