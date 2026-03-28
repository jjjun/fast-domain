# Project-Specific Voice Asset Extension

この文書は、consumer project 側で `audio` asset に voice 固有情報を紐づける設計メモです。

## 目的

generic asset と project-specific voice 情報を分離します。

- fast-domain:
  - 汎用的な audio asset を保持する
- consumer project:
  - voice 生成文脈を保持する

## 推奨モデル

関連付けは `asset_items.id` を基準にする 1:1 もしくは 1:N テーブルです。

```text
asset_items
  id
  type = "audio"
  storage_path
  identity_key
  ...

project_voice_assets
  id
  asset_item_id -> asset_items.id
  provider
  provider_voice_id
  provider_generation_id
  source_text
  prompt_text
  model_name
  settings_json
  speaker_ref_type
  speaker_ref_id
  status
  created_at
  updated_at
```

## 1:1 と 1:N

多くのケースでは 1:1 で十分です。

- 1:1
  - 1 つの audio asset に 1 つの voice 生成レコードを対応させる
- 1:N
  - 同じ audio asset に対して複数の生成履歴や派生管理を持たせたい場合に使う

ElevenLabs のような生成結果ファイルを主語に管理するなら、まずは 1:1 から始めるのが自然です。

## consumer project 側に置く情報

- provider 名
- provider 側 voice ID
- generation request / response metadata
- source text
- prompt
- model / option / parameter
- speaker / character の意味情報
- workflow 状態

## fast-domain 側に置く情報

- audio file 自体
- content-hash identity
- title / note / meta
- verification 対象の duration
- soft delete / purge

## relation cleanup

voice 拡張テーブルを持つ場合は、assets 側の relation cleanup hook と整合させます。

- soft delete 時
  - project 側 relation をどう扱うかは consumer project で決める
- purge 時
  - FK cascade もしくは明示 cleanup のどちらかに揃える

## docs に残すべき内容

consumer project 側 docs では次を明記しておくのがよいです。

- `audio + voice extension` を正規構成とすること
- `asset_item_id` を主な関連キーとすること
- provider metadata の schema
- delete / restore / purge 時の relation policy

## 参照先

- `docs/guides/tmp/voice_asset_consumer_migration_instructions.md`
- `docs/guides/tmp/assets_refactor_consumer_change_log_2026-03-28.md`
- `docs/guides/assets/README.md`

Last updated: 2026-03-28
