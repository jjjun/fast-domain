# Issue #029: create_invoke_task による Invoke-Arq ブリッジ

## ステータス
- **作成日**: 2026-03-17
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（要件整理中）

## 背景

Issue #012 では Arq cron 統合を進めるが、`create_invoke_task()` のような汎用ブリッジ機能は設計複雑度が高く、スコープ外とした。

一方で要件としては、次を同時に満たしたい。

- invoke タスクを手動実行できる
- 同じタスクを定期実行（Arq cron）にも載せられる

このため、Invoke タスクを Arq 実行関数へ安全に変換する専用設計が必要。

## 目的

- `create_invoke_task()` の仕様を定義する
- 引数・エラー・ログ・TaskLog 連携の責務境界を明確化する
- 実装可否を検証し、段階的実装計画を作る

## 検討項目

1. 実行インターフェース
- 入力: task name / parameters / task package
- 出力: status / stdout / stderr / error

2. 実行方式
- Arq から invoke を直接呼ぶか
- invoke service 層を経由して共通化するか

3. TaskLog 連携
- CLI / API / Arq でログ意味を揃えるか
- 実行元（source=cli/api/arq）をどう記録するか

4. エラーハンドリング
- invoke 側バリデーションエラーの扱い
- タイムアウト / リトライ境界

5. セキュリティ・公開範囲
- `api_enabled` と Arq 実行可否を連動させるか
- 内部タスクの実行ガード

## 実装計画（案）

### Phase 1: 仕様確定
- [ ] 関数シグネチャ確定
- [ ] 実行元別（CLI/API/Arq）の責務表を作成
- [ ] エラー分類を定義

### Phase 2: 最小実装
- [ ] `create_invoke_task()` 実装
- [ ] 単体テスト（正常/異常）
- [ ] 既存 TaskLog 連携への統合

### Phase 3: Arq 統合
- [ ] 012 Phase 3 worker での利用例を追加
- [ ] cron 実行シナリオの統合テスト
- [ ] ガイド追記

## 完了基準

- [ ] `create_invoke_task()` の仕様が文書化される
- [ ] 最小実装が unit test で検証される
- [ ] Arq worker で cron 実行可能であることを確認する
- [ ] 012 から参照される正式な依存 issue になる

## 関連 Issue

- [028_invoke_arq_integration.md](./028_invoke_arq_integration.md)
- [014_asset_verification_runtime_design.md](../completed/014_asset_verification_runtime_design.md)


