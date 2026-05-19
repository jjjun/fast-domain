# Feature Guide

fast-domain の feature 追加、有効化、自動登録を確認するための入口です。
router、task、model の登録は feature declaration の解決結果を基準に判断してください。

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

新機能を追加する前に、declaration ベースで何が解決されるかを確認してください。

## クイックリンク

新機能を追加するときは、まず [Feature Declaration Guide](./feature_declaration_guide.md) の「新機能追加ガイド」を確認してください。

## 関連ドキュメント

- [Config Hook Guide](../config_hook.md)
- [Testing Guide](../testing/README.md)
- `basekit.config_hook`
- `basekit.discovery`

`submod/repom` の config hook guide は repom 側の固有実装を確認する補助資料です。fast-domain の config hook / discovery 判断では、fast-domain guide と basekit 実装を基準にします。

Last updated: 2026-05-19
