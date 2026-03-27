# Issue #037-C: Model location 自動登録基盤

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **親 Issue**: #037
- **優先度**: 中
- **状態**: ✅ 完了

## 背景

Router/Task は `FeatureDeclaration` ベースで自動解決に移行済み。
一方、model location は `config_hook.py` の `apply_model_settings()` で手動追加している。

現状（抜粋）:

```python
for location in [
    'fast_domain.auth',
    'fast_domain.invoke',
]:
    if location not in config.model_locations:
        config.model_locations.append(location)
if hasattr(config, 'assets') and config.assets.enable:
    if config.assets.model_location not in config.model_locations:
        config.model_locations.append(config.assets.model_location)
```

## 問題

- model location だけ feature registry 解決から外れている
- `apply_model_settings()` が責務過多（model locations と prefix/excluded 管理が混在）
- feature の enable 判定と model 登録のルールが分散している

## 期待される動作

- `config.get_model_locations()` が task/router と同じマージ規則で解決する
  - 手動 `config.model_locations` 先行
  - feature 自動後置
  - 重複排除
- assets の model location は `config.assets.model_location` を動的に解決する
- `apply_model_settings()` は model_locations の列挙手書きを持たない

## 設計

### FeatureDeclaration 拡張

- `model_locations_attr: str | None` を追加（動的 attr 解決用）
- `assets` は `model_locations_attr="assets.model_location"`
- `auth` / `tasks` / `arq` / `info` は静的または不要を明示

### FastDomainConfig 追加

- `get_model_locations()` を追加
  - `self.model_locations` 先行
  - `DEFAULT_FEATURE_DECLARATIONS` を巡回
  - `model_locations_attr` または `model_locations` を解決
  - 重複排除

### config_hook 側

- `apply_model_settings()` の model location 追加ロジックを `config.get_model_locations()` に委譲
- 既存の `allowed_package_prefixes` / `model_excluded_dirs` 更新は維持

## 完了基準

- [x] `FeatureDeclaration` に `model_locations_attr` を追加
- [x] `DEFAULT_FEATURE_DECLARATIONS` の model location 宣言を追加
- [x] `FastDomainConfig.get_model_locations()` を実装
- [x] `apply_model_settings()` の model location 手書き列挙を削除
- [x] Unit Tests 追加・更新
- [x] 全テスト通過（557 passed, 18 skipped）

## 実装結果

- `feature_registry.py`
  - `FeatureDeclaration.model_locations_attr` を追加
  - model 宣言を追加
    - `auth`: `model_locations=("fast_domain.auth",)`
    - `tasks`: `model_locations=("fast_domain.invoke",)`
    - `assets`: `model_locations_attr="assets.model_location"`
- `config.py`
  - `FastDomainConfig.get_model_locations()` を追加
  - マージ規則は router/task と同一
    - 手動 `config.model_locations` 先行
    - feature 自動後置
    - 重複排除
- `config_hook.py`
  - `apply_model_settings()` は FastDomainConfig の場合 `config.get_model_locations()` に委譲
  - hook 適用順を整理し、feature enable 決定後に model 設定を適用
  - `hook_config_runtime_check()` でも再解決を明示
- `tests/unit_tests/test_config.py`
  - `get_model_locations()` のテストを追加

## 検証

- 差分テスト: 36 passed
- 全体テスト: 557 passed, 18 skipped

## 影響範囲

- `src/fast_domain/feature_registry.py`
- `src/fast_domain/config.py`
- `src/fast_domain/config_hook.py`
- `tests/unit_tests/test_config.py`
- `tests/unit_tests/test_config_hook_standalone.py`
