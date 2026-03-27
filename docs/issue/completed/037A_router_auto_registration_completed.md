# Issue #037-A: Router 自動登録基盤（Router フェーズ完了）

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **親 Issue**: #037
- **優先度**: 高
- **状態**: ✅ 完了

## 概要

#037 Router フェーズの実装完了チケット。

info ルーターの自動登録と、`FeatureDeclaration` による共通宣言基盤の導入を完了した。

## 実装内容

### 新規ファイル

#### `src/fast_domain/info/config.py`
```python
@dataclass
class InfoConfig:
    enable: bool = field(default=True)
    router_path: str = field(default="fast_domain.info")
```

#### `src/fast_domain/feature_registry.py`
```python
@dataclass(frozen=True)
class FeatureDeclaration:
    name: str
    enabled_attr: str
    router_path: str | None = None        # 静的文字列
    router_path_attr: str | None = None   # config 属性パス
    task_packages: tuple[str, ...] = field(default_factory=tuple)
    model_locations: tuple[str, ...] = field(default_factory=tuple)

DEFAULT_FEATURE_DECLARATIONS: tuple[FeatureDeclaration, ...] = (
    FeatureDeclaration(name="auth",   enabled_attr="auth.enable",   router_path="fast_domain.auth"),
    FeatureDeclaration(name="tasks",  enabled_attr="tasks.enable",  router_path="fast_domain.invoke"),
    FeatureDeclaration(name="assets", enabled_attr="assets.enable", router_path_attr="assets.router_path"),
    FeatureDeclaration(name="info",   enabled_attr="info.enable",   router_path_attr="info.router_path"),
)
```

### 変更ファイル

#### `src/fast_domain/config.py`
- `InfoConfig` / `FeatureDeclaration` / `DEFAULT_FEATURE_DECLARATIONS` のインポート追加
- `get_router_paths()` をレジストリ解決に移行
- 3 つのプライベートメソッド追加: `_is_feature_enabled()`, `_resolve_declaration_router_path()`, `_resolve_attr_path()`

#### `src/fast_domain/config_hook.py`
- `config.add_router_path("fast_domain.info")` 行を削除（info は InfoConfig.enable=True で自動登録）

#### `src/fast_domain/info/__init__.py`
- 副作用 import（`from fast_domain.info.routes import router`）を削除（循環 import 防止）

#### `tests/unit_tests/test_config.py`
- 既存テストの期待値更新
- 新規 4 件追加:
  - `test_info_router_is_auto_registered_by_default`
  - `test_manual_router_paths_take_priority_over_feature_auto_paths`
  - `test_info_router_is_not_added_when_disabled`
  - `test_assets_router_uses_configured_router_path`

## 解決した技術的課題

### 循環 import 問題
- `config.py` → `info.config` → `info/__init__.py` → `info/routes.py` → `config.py` のループ
- 解決: `info/__init__.py` の副作用 import を削除

### router_path の解釈曖昧性
- `"fast_domain.auth"` を属性パスとして誤解釈するバグ
- 解決: `router_path`（静的文字列）と `router_path_attr`（属性パス）を別フィールドに分離

## 設計上の決定（#037 から継承）

- 手動 `router_paths` 先行 + feature 自動後置 + 重複排除
- 後方互換期間なし（段階削除方針）
- `router_path` = 静的リテラル / `router_path_attr` = ドット区切りの config 属性パス

## テスト結果

```
16 tests passed
```

## 後続 Issue

- #037-B: Task package 自動登録基盤
- #037-C: Model location 自動登録基盤
- #037-D: config_hook 手書き最終整理
