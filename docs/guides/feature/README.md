# Feature Guide

fast-domain の feature 追加・有効化・自動登録の入口です。

## 最重要ドキュメント

### [Feature Declaration Guide](./feature_declaration_guide.md)

feature-based auto-registration の仕様を確認するときは、まずこの guide を読んでください。

主に次を説明しています。

- Feature Declaration とは何か
- `FeatureDeclaration` の項目と責務
- `DEFAULT_FEATURE_DECLARATIONS` に含まれる feature
- static declaration と dynamic declaration の違い
- `get_router_paths()`, `get_task_packages()`, `get_model_locations()` の解決方法
- manual 追加と auto 追加の共存
- deduplicate の方針

新機能追加の前に、まず declaration ベースで解決されることを理解する前提です。

## クイックリンク

新機能を追加するときは、まず [Feature Declaration Guide](./feature_declaration_guide.md) の
「新機能追加ガイド」を確認してください。

## 関連ドキュメント

- [Config Hook Guide](../config_hook.md)
- [repom Config Hook Guide](../../submod/repom/docs/guides/features/config_hook_guide.md)

Last updated: 2026-03-28
