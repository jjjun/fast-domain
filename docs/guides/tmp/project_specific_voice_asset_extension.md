# Project-Specific Voice Asset Extension

この文書は、consumer project 側で `audio` asset に voice 固有情報をぶら下げるための設計メモです。

## 目的

generic asset と project-specific voice 情報を分離する。

- fast-domain:
  - 汎用 audio asset を保持する
- consumer project:
  - voice 生成文脈を保持する

## 推奨モデル

推奨は `asset_items.id` を参照する付随テーブルです。

例:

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

次のどちらでもよいが、まずは 1:1 が扱いやすい。

- 1:1
  - 1 つの audio asset が 1 つの voice 生成レコードに対応する
- 1:N
  - 同じ audio asset を複数の voice 文脈から参照したい場合に使う

ElevenLabs のような生成結果をファイル単位で扱うなら、通常は 1:1 から始める方が自然。

## generic core と分離する情報

consumer project 側へ置くべき情報:

- provider 名
- provider 側 voice ID
- generation request / response metadata
- source text
- prompt
- model / option / parameter
- speaker や character の意味付け
- workflow 状態

fast-domain 側へ置く情報:

- 音声ファイル自体
- content hash identity
- title / note / meta
- verification 対象の duration
- soft delete / purge

## relation cleanup

voice 拡張 table を持つ場合は、assets の cleanup hook で project 側 relation cleanup を入れる設計が合う。

- soft delete 時:
  - project 側 relation をどう扱うか consumer project で決める
- purge 時:
  - FK cascade または明示 cleanup を使う

## docs に残すべき事項

consumer project 側では最低限、次を自前 docs に残す。

- `audio + voice extension` を正式構成とすること
- `asset_item_id` を主な参照キーとすること
- provider 依存 metadata の schema
- delete / restore / purge 時の relation ポリシー

Last updated: 2026-03-28
