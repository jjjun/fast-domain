# Issue #037-B: Task package 自動登録基盤

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **親 Issue**: #037
- **優先度**: 中
- **状態**: ✅ 完了

## 背景

#037-A により、router の自動登録が `FeatureDeclaration` 基盤で統一された。

現在、task packages の収集は `loader.py` 内で手動に行われている:

```python
# loader.py（現状）
task_packages = config.tasks.get_task_packages()
if getattr(config, "assets", None) and config.assets.enable:
    for package_name in config.assets.get_task_packages():
        if package_name not in task_packages:
            task_packages.append(package_name)
```

また `config_hook.py` では:

```python
config.tasks.task_packages = [
    "fast_domain.tasks",
    "fast_domain.assets.tasks",   # assets 機能の組み込みタスク
    "fast_domain.info.tasks",     # info 機能の組み込みタスク
]
```

`fast_domain.assets.tasks` と `fast_domain.info.tasks` は各機能の組み込みタスクなので、
機能が有効な場合に自動追加されるべきであり、config_hook の手書きに依存すべきではない。

追加整理として、`fast_domain.tasks.arq` のような互換ブリッジ経由ではなく、
Arq worker 管理タスクは `fast_domain.arq.tasks` を正規の task package として直接扱う。

## 問題

- `loader.py` が assets 有効時の追加ロジックを手動管理している（Router phase で排除したアンチパターン）
- `config_hook.py` が機能組み込みタスクを個別列挙している（機能追加時に忘れるリスク）
- `FeatureDeclaration` の `task_packages` / `task_packages_attr` フィールドが未活用
- `fast_domain.tasks.arq` が `fast_domain.arq.tasks` の再公開になっており、責務境界が曖昧

## 期待される動作

- `config.get_task_packages()` が router と同じマージ規則でパッケージ一覧を返す
  - 手動 `config.tasks.task_packages` を先行
  - 各機能の组み込みタスクを後置自動追加
  - 重複排除
- `loader.py` から手動 assets 追加ロジックを削除できる
- `config_hook.py` から `fast_domain.assets.tasks`, `fast_domain.info.tasks` を削除できる
- Arq 系 task は `fast_domain.arq.tasks` のみを正規の discovery 対象にできる

## 設計

### FeatureDeclaration への追加

`task_packages_attr: str | None` フィールドを追加:

- `router_path_attr` と同じ思想（動的 config 属性パス解決）
- 対象: assets（`config.assets.task_packages` は user-configurable）

```python
@dataclass(frozen=True)
class FeatureDeclaration:
    ...
    task_packages: tuple[str, ...] = field(default_factory=tuple)   # 静的
    task_packages_attr: str | None = None                           # 動的（新規）
    ...
```

### DEFAULT_FEATURE_DECLARATIONS の更新

```python
DEFAULT_FEATURE_DECLARATIONS = (
    FeatureDeclaration(name="auth",  ...),
    FeatureDeclaration(name="tasks", ...),
    FeatureDeclaration(
        name="arq",
        ...
        task_packages=("fast_domain.arq.tasks",),
    ),
    FeatureDeclaration(
        name="assets",
        ...
        task_packages_attr="assets.task_packages",   # 動的解決
    ),
    FeatureDeclaration(
        name="info",
        ...
        task_packages=("fast_domain.info.tasks",),   # 静的
    ),
)
```

### FastDomainConfig.get_task_packages()

```python
def get_task_packages(self) -> list[str]:
    from repom._.discovery import normalize_paths
    packages: list[str] = list(self.tasks.get_task_packages())

    for declaration in DEFAULT_FEATURE_DECLARATIONS:
        if not self._is_feature_enabled(declaration):
            continue

        feature_packages: list[str] = []
        if declaration.task_packages_attr:
            raw = self._resolve_attr_path(declaration.task_packages_attr)
            feature_packages = normalize_paths(raw)
        elif declaration.task_packages:
            feature_packages = list(declaration.task_packages)

        for pkg in feature_packages:
            if pkg not in packages:
                packages.append(pkg)

    return packages
```

### loader.py の変更

```python
# 変更前
task_packages = config.tasks.get_task_packages()
if getattr(config, "assets", None) and config.assets.enable:
    for package_name in config.assets.get_task_packages():
        if package_name not in task_packages:
            task_packages.append(package_name)

# 変更後
task_packages = config.get_task_packages()
```

### config_hook.py の変更

```python
# 変更前
config.tasks.task_packages = [
    "fast_domain.tasks",
    "fast_domain.assets.tasks",
    "fast_domain.info.tasks",
]

# 変更後（Issue #037-D 反映後）
# hand-written 指定は不要。
# fast_domain.tasks は FeatureDeclaration(name="tasks") から自動追加。
```

## マージ規則（#037 意思決定から継承）

- 手動 `config.tasks.task_packages` 先行
- feature 自動後置
- 重複排除

## 完了基準

- [x] `FeatureDeclaration` に `task_packages_attr` フィールド追加
- [x] `DEFAULT_FEATURE_DECLARATIONS` の assets / info / arq を更新
- [x] `FastDomainConfig.get_task_packages()` 実装
- [x] `loader.py` の手動 assets チェックを削除
- [x] `config_hook.py` から assets / info タスクパッケージを削除
- [x] `fast_domain.tasks` から arq ブリッジを除去し、`fast_domain.arq.tasks` を正規 package 化
- [x] Unit Tests 追加・更新
- [x] 全テスト通過（553 passed）

## 影響範囲

- `src/fast_domain/feature_registry.py`
- `src/fast_domain/config.py`
- `src/fast_domain/invoke/loader.py`
- `src/fast_domain/config_hook.py`
- `src/fast_domain/tasks/__init__.py`
- `src/fast_domain/tasks/arq.py`
- `tests/unit_tests/test_config.py`
