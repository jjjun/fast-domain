# Voice Asset Consumer Migration Instructions

この文書は、`fast_domain.assets` の generic core から `voice` を段階的に外す前提で、
consumer project 側で必要になる修正方針を整理した一時メモです。

## 結論

- fast-domain 側では generic `audio` を使う
- voice 生成に固有の意味や追加情報は consumer project 側で持つ
- consumer project 側では `asset_items.id` に紐づく付随テーブルまたは中間テーブルを作る

## なぜ `voice` を generic core に置かないのか

voice 生成は単なる音声ファイルではなく、次のような project-specific 情報を伴います。

- provider
- external voice ID
- external generation ID
- source text
- prompt / instruction
- generation parameters
- 話者やキャラクターの意味付け
- 利用フロー上の状態

これらは generic asset の責務ではなく、consumer project の業務データです。

## 推奨構成

### fast-domain 側

- `audio` asset を generic に保持する
- 音声ファイル本体の保存、identity、purge、verification を担当する

### consumer project 側

- project-specific な voice 拡張テーブルを持つ
- `asset_items.id` に foreign key で紐づける
- provider や generation metadata を保持する

## 紐付け先

推奨は `asset_item_audio.id` ではなく `asset_items.id` です。

理由:

- generic core の detail 実装に依存しすぎない
- 将来 `audio` detail の持ち方が変わっても影響が小さい
- project-specific 拡張の主語を「asset item」にできる

## 典型的な保持項目

consumer project 側の table には、例えば次を持たせる。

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

## 移行方針

1. consumer project 側に新しい voice 拡張 table を追加する
2. 既存の voice データがある場合は `audio` asset と新 table に移送する
3. project 側コードで `voice` ではなく `audio + voice extension` を参照するように切り替える
4. fast-domain 側から generic `voice` を段階的に撤去する

## 注意点

- fast-domain 側に provider 固有 field を追加しない
- `voice` の role や speaker 意味付けを generic enum にしない
- 生成依存 workflow は consumer project 側に置く

Last updated: 2026-03-28
