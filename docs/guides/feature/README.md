# Feature ガイド

fast-domain の機能別設定システムに関するドキュメントです。

## 📚 ドキュメント一覧

### [Feature Declaration Guide](./feature_declaration_guide.md) ⭐ 最重要

Feature-based auto-registration システムの詳細説明です。以下を学べます：

- Feature Declaration とは何か
- `FeatureDeclaration` の構造と各フィールドの意味
- `DEFAULT_FEATURE_DECLARATIONS` の全機能解説
- Static vs Dynamic declaration の使い分け
- `get_router_paths()`, `get_task_packages()`, `get_model_locations()` の仕組み
- マージ規則（manual → auto → dedup）の詳細
- **新機能追加時の手順と実装例**

## 🎯 クイックリンク

新機能を追加する際は、[Feature Declaration Guide](./feature_declaration_guide.md) の **「新機能追加ガイド」** セクションを参照してください。

## 📝 関連ドキュメント

- [Config Hook Guide](../config_hook.md) - 実行時設定カスタマイズ
- [repom Config Hook Guide](../../submod/repom/docs/guides/features/config_hook_guide.md) - 基盤仕様

---

**最終更新:** 2026-03-27
