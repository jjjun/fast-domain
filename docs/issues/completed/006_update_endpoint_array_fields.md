# Issue #006: update_endpoint に array_fields パラメータを追加

## ステータス
- **作成日**: 2025-12-09
- **完了日**: 2026-02-05
- **優先度**: 中
- **複雑度**: 中
- **状態**: 実装済み

## 問題説明
配列フィールド（`akas`, `genres` など）の更新には手動の特殊処理が必要で、
`update_endpoint` で標準化できていなかった。

## 期待される動作
`update_endpoint` デコレータに `array_fields` パラメータを追加し、
配列フィールド更新を標準化する。

## 実施内容
- `update_endpoint()` に `array_fields` パラメータを追加
- `update_model_fields()` に `array_fields` を渡す処理を追加

## 主要実装
- [src/fast_domain/endpoints/update.py](../../../src/fast_domain/endpoints/update.py)

## 完了基準
- [x] `update_endpoint()` に `array_fields` パラメータを追加
- [x] `update_model_fields()` に `array_fields` を渡す処理を実装
- [x] 既存コードとの互換性を維持

## 関連ドキュメント
- docs/guides/decorators/update_endpoint.md
- docs/guides/decorators/README.md

