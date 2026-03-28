# Voice Asset Consumer Migration Instructions

この文書は、`fast_domain.assets` の generic core から `voice` を撤去したことに伴い、
consumer project 側で必要になる修正をまとめた移行メモです。

## 要点

- fast-domain 側では generic `audio` のみを保持する
- `voice` 固有の生成情報や業務文脈は consumer project 側で持つ
- consumer project 側では `asset_items.id` に紐づく拡張テーブルを追加する

## なぜ `voice` を generic core に残さないのか

音声生成は単なる audio file ではなく、次のような project-specific 情報を伴います。

- provider
- external voice ID
- external generation ID
- source text
- prompt / instruction
- generation parameters
- speaker / character などの意味情報
- 生成 workflow 上の状態

これらは generic asset の責務ではなく、consumer project の設計責務です。

## 推奨構成

### fast-domain 側

- generic `audio` asset を提供する
- file identity / storage / verification / purge を担当する

### consumer project 側

- `voice` 用の project-specific テーブルを持つ
- `asset_items.id` を外部キーとして参照する
- provider や generation metadata を保持する

## 関連付け先

関連付けは `asset_item_audio.id` ではなく `asset_items.id` を基準にします。

理由:

- generic core の detail model に依存しすぎない
- 将来 `audio` detail の持ち方が変わっても影響を受けにくい
- project-specific な主語を asset item に保ちやすい

## 最低限の想定カラム

consumer project 側の voice テーブルには、まず次の項目があれば十分です。

- `asset_item_id`
- `provider`
- `provider_voice_id`
- `provider_generation_id`
- `source_text`
- `prompt_text`
- `model_name`
- `settings_json`
- `speaker_ref_type`
- `speaker_ref_id`
- `character_name`
- `status`

## 移行手順

1. consumer project 側に新しい voice 拡張テーブルを追加する
2. 既存の voice データがある場合は `audio` asset と新テーブルへ移す
3. project 側コードを `voice` 参照から `audio + voice extension` 参照へ切り替える
4. fast-domain 側の generic `voice` を前提にしたコードを削除する

## 参照先

- `docs/guides/tmp/project_specific_voice_asset_extension.md`
- `docs/guides/tmp/assets_refactor_consumer_change_log_2026-03-28.md`
- `docs/guides/tmp/assets_refactor_docs_index.md`

Last updated: 2026-03-28
