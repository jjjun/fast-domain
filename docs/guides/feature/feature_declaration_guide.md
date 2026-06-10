# Feature Declaration ガイド

fast-domain の Feature Declaration システムについて学ぶためのガイドです。

## 📖 概要

Feature Declaration は、fast-domain の **ルーター、タスク、モデル** を **自動登録** するための基盤システムです。

### 設計思想（Why）

従来のアプローチ:
```python
# config_hook.py で手動設定
config.router_paths = ["...", "..."]
config.tasks.task_packages = ["...", "..."]
config.model_locations = ["...", "..."]
```

問題点:
- 各機能が `config_hook.py` で分散して記述される
- 機能の有効/無効と設定位置が離れている
- 新機能追加時に複数の場所を修正する必要がある

**Feature Declaration の解決策:**
- 各機能の宣言を **一箇所に集約** → `src/fast_domain/feature_registry.py`
- 機能の有効/無効と配置情報を **同時に指定**
- 自動解決 → マージ → デデュプ → 完了

## 🏗️ FeatureDeclaration の構造

```python
@dataclass(frozen=True)
class FeatureDeclaration:
    """Minimal declaration used by router/task/model auto-resolution phases."""

    name: str                                        # 機能の名前
    enabled_attr: str                                # 有効/無効を判定する属性パス
    router_path: str | None = None                   # ルーターの静的パス
    router_path_attr: str | None = None              # ルーターを動的に取得する属性パス
    task_packages: tuple[str, ...] = (...)           # タスクの静的パッケージ
    task_packages_attr: str | None = None            # タスクを動的に取得する属性パス
    arq_definition_packages: tuple[str, ...] = (...) # Arq definition package
    arq_definition_packages_attr: str | None = None  # Arq definition package を動的に取得
    model_locations: tuple[str, ...] = (...)         # モデルの静的位置
    model_locations_attr: str | None = None          # モデルを動的に取得する属性パス
```

### 各フィールドの詳細

#### `name: str`
機能の識別子 （例: `"auth"`, `"tasks"`, `"assets"`）

#### `enabled_attr: str`
機能の有効/無効を判定する設定属性へのパス。
```python
# 例: enabled_attr = "auth.enable"
# 意味: config.auth.enable == True のときにこの機能を有効化
```

#### Static Route: `router_path`, `task_packages`, `model_locations`
機能の配置が **固定の場合** に使用します。

例:
```python
FeatureDeclaration(
    name="auth",
    enabled_attr="auth.enable",
    router_path="fast_domain.auth.api",  # 固定パス
    model_locations=("fast_domain.auth",),  # 固定位置
)
```

**いつ使うか:**
- 組み込み機能（`auth`, `tasks` など）
- パス変更の予定がないもの

#### Dynamic Route: `router_path_attr`, `task_packages_attr`, `model_locations_attr`
機能の配置が **動的な場合** に使用します。

例:
```python
FeatureDeclaration(
    name="assets",
    enabled_attr="assets.enable",
    router_path_attr="assets.router_path",  # 動的に config.assets.router_path から取得
    task_packages_attr="assets.task_packages",  # 動的に取得
    model_locations_attr="assets.model_location",  # 動的に取得
)
```

**いつ使うか:**
- 利用者が自由にカスタマイズできる拡張機能（`assets` など）
- パスが設定時に決まるもの

### Static vs Dynamic の選択基準

| 条件 | 使用フィールド | 例 |
|------|--------------|-----|
| パスが変更不可（組み込み機能） | `router_path` など | `auth`, `tasks` |
| パスが変更可能（ユーザー設定） | `router_path_attr` など | `assets` |

## 📋 DEFAULT_FEATURE_DECLARATIONS

`src/fast_domain/feature_registry.py` で定義されている標準機能宣言です。

### `auth` - 認証機能

```python
FeatureDeclaration(
    name="auth",
    enabled_attr="auth.enable",
    router_path="fast_domain.auth.api",
    task_packages=("fast_domain.auth.tasks",),
    model_locations=("fast_domain.auth",),
)
```

**説明:**
- ルーター: `fast_domain.auth.api` （固定）
- モデル位置: `fast_domain.auth` パッケージ配下（固定）
- 有効化: `config.auth.enable == True`

### `tasks` - Invoke タスク統合

```python
FeatureDeclaration(
    name="tasks",
    enabled_attr="tasks.enable",
    router_path="fast_domain.invoke.api",
    task_packages=("fast_domain.tasks", "fast_domain.invoke.tasks"),
    model_locations=("fast_domain.invoke",),
)
```

**説明:**
- ルーター: `fast_domain.invoke.api` （固定）
- タスクパッケージ: `fast_domain.tasks` （固定）
- モデル位置: `fast_domain.invoke` パッケージ配下（固定）
- 有効化: `config.tasks.enable == True`

### `arq` - Arq/Redis タスクキュー

```python
FeatureDeclaration(
    name="arq",
    enabled_attr="arq.enable",
    task_packages=("fast_domain.arq.tasks",),
)
```

**説明:**
- タスクパッケージのみ宣言（ルーターなし）
- 有効化: `config.arq.enable == True`

Arq worker definition package は、必要に応じて
`arq_definition_packages` / `arq_definition_packages_attr` で宣言できます。
現行の組み込み feature では `assets` がこの拡張を使っています。

### `assets` - アセット機能（拡張可能）

```python
FeatureDeclaration(
    name="assets",
    enabled_attr="assets.enable",
    router_path_attr="assets.router_path",
    task_packages_attr="assets.task_packages",
    arq_definition_packages_attr="assets.arq_definition_packages",
    model_locations_attr="assets.model_location",
)
```

**説明:**
- 全て動的（ユーザーがカスタマイズ可能）
- ルーター: `config.assets.router_path` から取得
- タスクパッケージ: `config.assets.task_packages` から取得
- Arq definition package: `config.assets.arq_definition_packages` から取得
- モデル位置: `config.assets.model_location` から取得
- 有効化: `config.assets.enable == True`

### `info` - システム情報エンドポイント

```python
FeatureDeclaration(
    name="info",
    enabled_attr="info.enable",
    router_path_attr="info.router_path",
    task_packages=("fast_domain.info.tasks",),
)
```

**説明:**
- ルーター: 動的に `config.info.router_path` から取得
- タスクパッケージ: 固定で `fast_domain.info.tasks`
- 混合戦略（一部static、一部dynamic）
- 有効化: `config.info.enable == True`

### `ai` - インプロセス MCP サーバ（拡張可能）

```python
FeatureDeclaration(
    name="ai",
    enabled_attr="ai.enable",
    router_path_attr="ai.router_path",
)
```

**説明:**
- ルーター: 動的に `config.ai.router_path` から取得（既定 `fast_domain.ai.api`）
- 有効化: `config.ai.enable == True`（既定は無効）
- MCP ツールパッケージの探索は `FeatureDeclaration` ではなく `ai` feature 自身が
  `config.ai.tool_packages` を読んで行う（共有 dataclass にツール用フィールドは追加しない）
- mount や lifecycle は `ai_lifespan`（`load_lifecycle_hooks` が `config.ai.enable`
  のときに登録）で処理される。詳細は [AI (MCP) Guide](../ai/README.md) を参照

## 🔄 解決メカニズム

Feature Declaration システムは router / task / Arq definition / model の
解決メソッドを提供します。

### 1. `config.get_router_paths()` - ルーター解決

**目的:** マージされた全ルーターパスを取得

**仕組み:**
```python
def get_router_paths(self) -> list[str]:
    """マージされた全ルーターパス（手動 + 機能自動 + 重複排除）"""
    paths = list(self.router_paths) if self.router_paths else []
    
    for feature in DEFAULT_FEATURE_DECLARATIONS:
        if not _is_feature_enabled(self, feature):
            continue
        
        # Static: router_path から取得
        if feature.router_path:
            if feature.router_path not in paths:
                paths.append(feature.router_path)
        
        # Dynamic: router_path_attr から取得
        if feature.router_path_attr:
            value = _resolve_attr_path(self, feature.router_path_attr)
            if value and value not in paths:
                paths.append(value)
    
    return paths
```

**使用例:**
```python
# config.py で定義
config.router_paths = ["myapp.routes"]

# 実行時に呼び出し
all_paths = config.get_router_paths()
# → ["myapp.routes", "fast_domain.auth.api", "fast_domain.invoke.api", ...]
```

### 2. `config.get_task_packages()` - タスク解決

**目的:** マージされた全タスクパッケージを取得

**仕組み:**
```python
def get_task_packages(self) -> list[str]:
    """マージされた全タスクパッケージ（手動 + 機能自動 + 重複排除）"""
    packages = []
    
    # 手動設定を先に追加
    if self.tasks and self.tasks.task_packages:
        if isinstance(self.tasks.task_packages, str):
            packages.append(self.tasks.task_packages)
        else:
            packages.extend(self.tasks.task_packages)
    
    # 機能から自動追加
    for feature in DEFAULT_FEATURE_DECLARATIONS:
        if not _is_feature_enabled(self, feature):
            continue
        
        # Static: task_packages から取得
        if feature.task_packages:
            for pkg in feature.task_packages:
                if pkg not in packages:
                    packages.append(pkg)
        
        # Dynamic: task_packages_attr から取得
        if feature.task_packages_attr:
            value = _resolve_attr_path(self, feature.task_packages_attr)
            if value:
                if isinstance(value, str):
                    if value not in packages:
                        packages.append(value)
                else:
                    for pkg in value:
                        if pkg not in packages:
                            packages.append(pkg)
    
    return packages
```

**使用例:**
```python
# config_hook.py で設定
config.tasks.enable = True
config.tasks.task_packages = "myapp.tasks"

# 実行時に呼び出し
all_packages = config.get_task_packages()
# → ["myapp.tasks", "fast_domain.tasks", "fast_domain.invoke.tasks", ...]
```

### 3. `config.get_model_locations()` - モデル位置解決

**目的:** マージされた全モデル位置を取得

**仕組み:**
`get_router_paths()` と `get_task_packages()` と同じパターンです。

**使用例:**
```python
# 実行時に呼び出し
all_locations = config.get_model_locations()
# → ["fast_domain.auth", "fast_domain.invoke", "fast_domain.info.models", ...]
```

## 📊 マージ規則の詳細

3 つの解決メソッド全て、共通のマージ規則に従います。

### 規則: 手動 → 自動 → 重複排除

```
┌─────────────────────────────────────┐
│ 手動設定値の収集                     │
│ (config.router_paths など)          │
└────────────┬────────────────────────┘
             │
             ▼
┌─────────────────────────────────────┐
│ Feature Declaration から自動追加     │
│ (enabled なもののみ)                 │
│ static + dynamic 値を合算            │
└────────────┬────────────────────────┘
             │
             ▼
┌─────────────────────────────────────┐
│ 重複排除 (deduplicate)              │
│ 手動設定値を優先、                   │
│ 後はじゃ出現順で保持                │
└────────────┬────────────────────────┘
             │
             ▼
     結果の配列を返却
```

### マージ順序の保証

**保証:**
1. 手動設定の項目は先頭に出現
2. Feature から自動追加された項目は後に出現
3. 重複は除外（最初の出現を保持）

**例:**
```python
# 設定
config.router_paths = ["myapp.routes", "shared.routes"]
config.auth.enable = True        # router_path = "fast_domain.auth.api"
config.tasks.enable = True       # router_path = "fast_domain.invoke.api"
config.assets.enable = False     # 無効 → 追加されない

# 結果
config.get_router_paths()
# → ["myapp.routes", "shared.routes", "fast_domain.auth.api", "fast_domain.invoke.api"]
```

## 🚀 新機能追加ガイド

新しい機能を fast-domain に追加する際の手順です。

### ステップ 1: Feature Declaration を追加

`src/fast_domain/feature_registry.py` の `DEFAULT_FEATURE_DECLARATIONS` に新しいエントリを追加します。

**パターン A: Static Route（パス固定）**
```python
FeatureDeclaration(
    name="mypkg",
    enabled_attr="mypkg.enable",
    router_path="fast_domain.mypkg",           # 固定パス
    task_packages=("fast_domain.mypkg.tasks",),  # 固定パッケージ
    model_locations=("fast_domain.mypkg",),      # 固定位置
)
```

**パターン B: Dynamic Route（ユーザー設定）**
```python
FeatureDeclaration(
    name="mypkg",
    enabled_attr="mypkg.enable",
    router_path_attr="mypkg.router_path",         # 動的取得
    task_packages_attr="mypkg.task_packages",    # 動的取得
    model_locations_attr="mypkg.model_location",  # 動的取得
)
```

**パターン C: 混合（一部fixed、一部dynamic）**
```python
FeatureDeclaration(
    name="mypkg",
    enabled_attr="mypkg.enable",
    router_path="fast_domain.mypkg",             # 固定
    task_packages_attr="mypkg.task_packages",    # 動的
)
```

### ステップ 2: Config クラスに対応フィールドを追加

Dynamic Route を使う場合、`src/fast_domain/config.py` の対応するクラスにフィールドを追加します。

**例: `assets` 機能の場合**
```python
@dataclass
class AssetsConfig:
    enable: bool = False
    router_path: str = "..."      # dynamic router_path_attr で参照される
    task_packages: str | list[str] | None = None  # dynamic task_packages_attr で参照される
    model_location: str = "..."   # dynamic model_locations_attr で参照される
```

### ステップ 3: config_hook.py で必要に応じて初期化

Dynamic Route の場合、`config_hook.py` で初期値を設定することができます。

```python
def hook_config(config):
    # ユーザーがカスタマイズしなかった場合のデフォルト値を設定
    if not config.mypkg.router_path:
        config.mypkg.router_path = "fast_domain.mypkg"
    
    return config
```

### ステップ 4: 有効化フラグを設定

`config_hook.py` で機能を有効化します。

```python
def hook_config(config):
    config.mypkg.enable = True
    # 必要に応じて他の設定も付加
    return config
```

## 📝 実装例：新機能 "reporting" を追加

例: 報告機能（ルーター、タスク両方を持つ新機能）を追加する手順

### 1. Feature Declaration を追加

```python
# src/fast_domain/feature_registry.py

DEFAULT_FEATURE_DECLARATIONS: tuple[FeatureDeclaration, ...] = (
    # ... 既存の宣言 ...
    
    FeatureDeclaration(
        name="reporting",
        enabled_attr="reporting.enable",
        router_path="fast_domain.reporting",
        task_packages=("fast_domain.reporting.tasks",),
        model_locations=("fast_domain.reporting",),
    ),
)
```

### 2. ReportingConfig をコンフィグに追加

```python
# src/fast_domain/config.py

@dataclass
class ReportingConfig:
    """Reporting 機能の設定"""
    enable: bool = field(default=False)
    # 必要に応じて他のフィールドを追加

@dataclass
class FastDomainConfig:
    # ... 既存フィールド ...
    reporting: ReportingConfig = field(default_factory=ReportingConfig)
```

### 3. config_hook.py で有効化

```python
# config_hook.py

def hook_config(config):
    # reporting 機能を有効化
    config.reporting.enable = True
    
    return config
```

### 4. 実装ファイルを作成

```
src/fast_domain/reporting/
├── __init__.py
├── routes.py          # ルーター定義
├── models.py          # モデル定義
└── tasks/
    ├── __init__.py
    └── reports.py     # タスク定義
```

### 5. 自動登録を確認

実行時に、以下が自動入力されます：
- ルーター: `fast_domain.reporting` が `get_router_paths()` に追加される
- タスク: `fast_domain.reporting.tasks` が `get_task_packages()` に追加される
- モデル: `fast_domain.reporting` が `get_model_locations()` に追加される

その後、`config_hook.py` は通常の処理を継続します（`apply_model_settings()` 等）。

## 🔍 トラブルシューティング

### Q: 機能が有効なのに auto-register されない

**A:** `enabled_attr` の値を確認してください。

```python
# 例: 以下のいずれかを確認
config.mypkg.enable == True
# または
config.my.pkg.enable == True  # (enabled_attr = "my.pkg.enable" の場合)
```

### Q: Dynamic Route の値が取得されない

**A:** `*_attr` フィールドの属性パスが正しいか確認してください。

```python
# OK: config.assets.router_path が存在する
FeatureDeclaration(
    name="assets",
    router_path_attr="assets.router_path",
)

# NG: config.asset.router_path は存在しない
FeatureDeclaration(
    name="assets",
    router_path_attr="asset.router_path",  # typo
)
```

### Q: 重複排除が動作していない

**A:** リストを比較する際、順序と値が完全に一致する必要があります。

```python
# NG: 重複する値
config.router_paths = ["myapp.routes", "fast_domain.auth.api"]
# とFeatureDeclaration で "fast_domain.auth.api" も宣言されていると...
config.get_router_paths()
# → ["myapp.routes", "fast_domain.auth.api"]  # 後の "fast_domain.auth.api" は除外される
```

## 📚 関連ドキュメント

- [Config Hook Guide](../config_hook.md) - 実行時カスタマイズ
- [Architecture Vision](../architecture_vision.md) - 全体設計

---

**最終更新:** 2026-03-27
