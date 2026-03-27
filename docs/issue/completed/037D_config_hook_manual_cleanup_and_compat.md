# Issue #037-D: config_hook 手書き削減と互換整理

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **親 Issue**: #037
- **優先度**: 中
- **状態**: ✅ 完了

## 背景

#037-A/B/C により router/task/model の feature 宣言解決が整備された。
残タスクは `config_hook.py` に残る手書き依存の最小化と、互換性を維持した整理である。

## 実施内容

- `config_hook.py` の以下を削減
  - 削除: `config.tasks.task_packages = ["fast_domain.tasks"]`
- `feature_registry.py` に移管
  - `tasks` feature へ `task_packages=("fast_domain.tasks",)` を追加

これにより、`fast_domain.tasks` の base task package も feature 宣言経由で解決される。

## 期待される効果

- Task package 解決のルールが `FeatureDeclaration` に一元化される
- `config_hook.py` の個別手書きが 1 箇所減る
- 既存の手動先行マージ規則は維持される

## 互換性

- `config.tasks.task_packages` に手動値を与えた場合は従来どおり先行
- `config.tasks.enable=True` かつ手動未設定時は `fast_domain.tasks` が feature 追加される
- 既存の `arq/info/assets` 自動追加と重複排除は維持

## 検証

- 差分テスト: 27 passed
- 全体テスト: 557 passed, 18 skipped

## 影響範囲

- `src/fast_domain/feature_registry.py`
- `src/fast_domain/config_hook.py`
- `tests/unit_tests/invoke/test_loader.py`
