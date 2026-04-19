# Issue #015: タスクローダーの複数ディレクトリ対応

## ステータス
- **作成日**: 2026-01-30
- **完了日**: 2026-02-05
- **優先度**: 中
- **複雑度**: 中
- **状態**: 方針変更により完了

## 問題説明
invoke タスクローダーが複数ディレクトリを直接読み込めないため、
`task_directories` の導入が必要と考えていた。

## 結論（方針変更）
**タスク読み込みはパッケージベースに統一**し、repom の `discovery.py`（`import_from_packages`）を使用する方針で確定。
そのため、ディレクトリ指定の複数対応は **現時点では実装しない**。

## 実施内容
- `config.tasks.task_packages` によるパッケージベース運用を採用
- タスク読み込みは `repom._.discovery.import_from_packages` を使用
- Issue 013 の当初目的（複数ディレクトリ対応）は **方針変更によりクローズ**

## 影響・備考
- **ディレクトリ指定を将来的に復活させる場合**は、fast-domain 側ではなく
  **repom の `discovery.py` にディレクトリ解決/読み込み機能を追加**する方針が妥当。
- 既存の `task_directory` は後方互換として残るが、新規では `task_packages` を推奨。

## 完了基準
- パッケージベース運用が標準化されていること
- `load_tasks_from_config()` が repom discovery を利用していること
- ドキュメントと方針が一致していること

## 関連ドキュメント
- docs/guides/invoke/README.md
- docs/guides/invoke/loader.md
- docs/guides/invoke/configuration.md

