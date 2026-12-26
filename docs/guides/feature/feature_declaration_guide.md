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
    task_packages=("fast_domain.auth.tasks",),  # 固定パッケージ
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
    arq_definition_packages_attr="assets.arq_definition_packages",  # 動的に取得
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
- タスクパッケージ: `fast_domain.auth.tasks` （固定）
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
- タスクパッケージ: `fast_domain.tasks` / `fast_domain.invoke.tasks` （固定）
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
- 有効化: `config.info.enable == True`（既定値は auth extra が利用可能な場合に `True`）

### `ai` - インプロセス MCP サーバ（拡張可能）

```python
FeatureDeclaration(
    name="ai",
    enabled_attr="ai.enable",
    router_path_attr="ai.router_path",
    task_packages=("fast_domain.ai.tasks",),
)
```

**説明:**
- ルーター: ai package はルーターを定義しないので、登録されるルーターはない。`config.ai.enable` が
  真のとき、`config.ai.router_path` の値（既定 `fast_domain.ai.api`）が `config.get_router_paths()` に
  加わるが、この設定は現在、MCP の mount に影響しない。値を変えても、mount は移動も無効化もされない。
  ただし、この値の package は router discovery が import するので、import できない package や
  `config.allowed_package_prefixes` の範囲外の package を指定すると、discovery の失敗になる
  （`config.discovery_strict` が偽なら ERROR ログを出してその package を読み飛ばし、真なら
  `DiscoveryStrictError` で起動が失敗する）
- タスクパッケージ: `fast_domain.ai.tasks` （固定。invoke タスク `ai.doctor`）
- 有効化: `config.ai.enable == True`（既定は無効）
- MCP ツールパッケージの探索は `FeatureDeclaration` ではなく `ai` feature 自身が
  `config.ai.tool_packages` を読んで行う（共有 dataclass にツール用フィールドは追加しない）
- mount や lifecycle は `ai_lifespan`（`load_lifecycle_hooks` が `config.ai.enable`
  のときに登録）で処理される。詳細は [AI (MCP) Guide](../ai/README.md) を参照

### `errorlog` - エラーログ機能

```python
FeatureDeclaration(
    name="errorlog",
    enabled_attr="errorlog.enable",
    router_path_attr="errorlog.router_path",
    task_packages=("fast_domain.errorlog.tasks",),
    model_locations=("fast_domain.errorlog",),
)
```

**説明:**
- ルーター: 動的に `config.errorlog.router_path` から取得（既定 `fast_domain.errorlog.api`）
- タスクパッケージ: 固定で `fast_domain.errorlog.tasks`
- モデル位置: 固定で `fast_domain.errorlog`
- 有効化: `config.errorlog.enable == True`（既定は無効）
- 詳細は [errorlog](../errorlog.md) を参照

## 🔄 解決メカニズム

Discovery failure policy は `FastDomainConfig.discovery_strict` で設定します。既定値は
`False` で、失敗した router / task / model package をログに記録して読み飛ばします。
`True` にすると `DiscoveryStrictError` が module 名と例外を含めて送出され、壊れた feature
package を使った起動や task listing を失敗させます。CI の `CONFIG_HOOK` では
`config.discovery_strict = True` を推奨します。

Feature Declaration システムは router / task / Arq definition / model の
解決メソッドを提供します。

### 1. `config.get_router_paths()` - ルーター解決

**目的:** マージされた全ルーターパスを取得

**仕組み:**
```python
def get_router_paths(self) -> list[str]:
    return self._resolve_feature_paths(
        self.router_paths,
        static_field="router_path",
        dynamic_field="router_path_attr",
    )

def _resolve_feature_paths(self, manual_values, *, static_field, dynamic_field):
    paths = []

    def add_paths(values):
        # str はカンマ区切りで分割、list はそのまま。重複は先勝ちで除外
        for value in normalize_paths(values):
            if value not in paths:
                paths.append(value)

    add_paths(manual_values)  # 手動設定を先に追加

    for declaration in DEFAULT_FEATURE_DECLARATIONS:
        if not self._is_feature_enabled(declaration):
            continue

        dynamic_attr = getattr(declaration, dynamic_field)
        if dynamic_attr:
            # *_attr を宣言している feature は dynamic 値だけを使う
            add_paths(self._resolve_attr_path(dynamic_attr))
        else:
            # *_attr がない場合だけ static 値を使う
            add_paths(getattr(declaration, static_field))

    return paths
```

**使用例:**
```python
# config_hook.py で設定
config.router_paths = ["myapp.routes"]
config.allowed_package_prefixes.add("myapp.")  # router_paths の package を許可する

# 実行時に呼び出し
all_paths = config.get_router_paths()
# → ["myapp.routes", "fast_domain.auth.api", "fast_domain.invoke.api", ...]
```

> **注意: `allowed_package_prefixes` の追加が必要です。**
> `discover_routers()` は `config.allowed_package_prefixes`（既定 `{"fast_domain."}`）の
> 範囲外の package を discovery の失敗として扱い、import しません。
> `discovery_strict` が `True` なら範囲外の package 名を含む `DiscoveryStrictError` で
> 起動が失敗し、`False` なら ERROR ログに出して他の package の router だけを登録します
> （登録できる router がなければ `No routers were registered ...` を ERROR ログに出します）。
> fast-domain 自身の hook は `apply_model_settings()`
> （`config_hooks/model.py`）で `src.` / `repom.` / `fast_domain.` を追加しています。
> 下流 project の hook では、`router_paths` に使う prefix を自分で追加してください。

### 2. `config.get_task_packages()` - タスク解決

**目的:** マージされた全タスクパッケージを取得

**仕組み:**
```python
def get_task_packages(self) -> list[str]:
    return self._resolve_feature_paths(
        self.tasks.get_task_packages(),  # normalize_paths(config.tasks.task_packages)
        static_field="task_packages",
        dynamic_field="task_packages_attr",
    )
```

手動設定の収集と feature ごとの解決は `get_router_paths()` と同じ
`_resolve_feature_paths()` です。`task_packages` は str でも list でも指定でき、
str はカンマ区切りで分割されます。

**使用例:**
```python
# config_hook.py で設定
config.tasks.enable = True
config.tasks.task_packages = "myapp.tasks"
# task loader は myapp. を組み込みで許可するため、この例では任意。
# 組み込み prefix 外の package や router_paths にも使う prefix では必須
config.allowed_package_prefixes.add("myapp.")

# 実行時に呼び出し
all_packages = config.get_task_packages()
# → ["myapp.tasks", "fast_domain.tasks", "fast_domain.invoke.tasks", ...]
```

> **注意:** task loader は組み込み prefix（`fast_domain.` / `src.` / `app.` /
> `myapp.` / `tasks` / `tests.`）と `config.allowed_package_prefixes` の和集合で
> package を検証します。どちらにも合わない package は、router と同じく discovery の失敗として
> 扱われます。`discovery_strict` が `True` なら `DiscoveryStrictError` が送出され、`False` なら
> ERROR ログを出して、その package の task だけが読み込まれません。詳細は
> [Config Hook Guide](../config_hook.md#router--task-package-の許可-prefix) を参照してください。

### 3. `config.get_model_locations()` - モデル位置解決

**目的:** マージされた全モデル位置を取得

**仕組み:**
`get_router_paths()` と `get_task_packages()` と同じ `_resolve_feature_paths()` を使います
（`get_arq_definition_packages()` も同様です）。

**使用例:**
```python
# 実行時に呼び出し
all_locations = config.get_model_locations()
# → ["fast_domain.auth", "fast_domain.invoke", "fast_domain.assets", ...]
# info は model_locations を宣言しないため、有効でも含まれない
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
│ *_attr 宣言あり: dynamic 値のみ     │
│ *_attr 宣言なし: static 値          │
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

### static と dynamic の優先

feature ごとに、`*_attr`（`router_path_attr` など）が宣言されていれば dynamic 値**だけ**を使い、
static 値（`router_path` など）は参照しません。dynamic 値が `None` や空でも static には
フォールバックしません。static 値は `*_attr` が宣言されていない場合にだけ使われます。

### マージ順序の保証

**保証:**
1. 手動設定の項目は先頭に出現
2. Feature から自動追加された項目は後に出現
3. 重複は除外（最初の出現を保持）

**例:**
```python
# 設定
config.router_paths = ["myapp.routes", "shared.routes"]
config.allowed_package_prefixes.update({"myapp.", "shared."})  # router_paths の package を許可
config.auth.enable = True        # router_path = "fast_domain.auth.api"
config.tasks.enable = True       # router_path = "fast_domain.invoke.api"
config.assets.enable = False     # 無効 → 追加されない

# 結果
config.get_router_paths()
# → ["myapp.routes", "shared.routes", "fast_domain.auth.api",
#    "fast_domain.invoke.api", "fast_domain.info.api"]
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
    router_path="fast_domain.mypkg.api",         # 固定パス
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
    router_path="fast_domain.mypkg.api",         # 固定
    task_packages_attr="mypkg.task_packages",    # 動的
)
```

### ステップ 2: Config クラスに対応フィールドを追加

Dynamic Route を使う場合、feature ごとの sub-config（`src/fast_domain/<feature>/config.py`）に
フィールドを追加します。`FastDomainConfig`（`src/fast_domain/config.py`）はその sub-config を
field として保持します。

**例: `assets` 機能の場合**
```python
# src/fast_domain/assets/config.py
@dataclass
class AssetConfig:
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
        config.mypkg.router_path = "fast_domain.mypkg.api"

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

例: 報告機能（ルーター、タスク、モデルを持つ新機能）を fast-domain に追加する手順

### 1. Feature Declaration を追加

```python
# src/fast_domain/feature_registry.py

DEFAULT_FEATURE_DECLARATIONS: tuple[FeatureDeclaration, ...] = (
    # ... 既存の宣言 ...

    FeatureDeclaration(
        name="reporting",
        enabled_attr="reporting.enable",
        router_path="fast_domain.reporting.api",
        task_packages=("fast_domain.reporting.tasks",),
        model_locations=("fast_domain.reporting",),
    ),
)
```

### 2. ReportingConfig をコンフィグに追加

```python
# src/fast_domain/reporting/config.py

@dataclass
class ReportingConfig:
    """Reporting 機能の設定"""
    enable: bool = field(default=False)
    # 必要に応じて他のフィールドを追加
```

```python
# src/fast_domain/config.py

from fast_domain.reporting.config import ReportingConfig

@dataclass
class FastDomainConfig(Config):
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

ルーターは `api` package に置きます。組み込み feature のルーターの package は、どれも `api` という
名前です（`fast_domain.auth.api`、`fast_domain.invoke.api`、`fast_domain.assets.api`、
`fast_domain.info.api`、`fast_domain.errorlog.api`）。

```
src/fast_domain/reporting/
├── __init__.py
├── config.py          # ReportingConfig
├── models.py          # モデル定義
├── api/
│   ├── __init__.py    # ROUTERS を公開する
│   └── routes.py      # ルーター定義
└── tasks/
    ├── __init__.py
    └── reports.py     # タスク定義
```

`discover_routers()`（`src/fast_domain/routes.py`）は、ルーターの package とその配下の各 module から、
`ROUTERS`、なければ `router` という名前の属性を集めます。`api/__init__.py` は、`fast_domain.info.api`
と同じ形でルーターを公開します。

```python
# src/fast_domain/reporting/api/__init__.py

from .routes import router

ROUTERS = (router,)
```

### 5. 自動登録を確認

`config.reporting.enable` が真のとき、次の値が解決結果に加わります。

- ルーター: `fast_domain.reporting.api` が `get_router_paths()` に加わる
- タスク: `fast_domain.reporting.tasks` が `get_task_packages()` に加わる
- モデル: `fast_domain.reporting` が `get_model_locations()` に加わる

fast-domain 自身の hook では、`apply_model_settings()`（`config_hooks/model.py`）が
`config.get_model_locations()` の結果を `config.model_locations` に書き込みます。

### 6. feature declaration の外で必要な配線を確認

feature declaration が解決するのは、ルーターの package、タスクパッケージ、Arq definition package、
モデル位置だけです。組み込み feature は、必要に応じて次の場所にも処理を持っています。
新しい feature に当てはまるものを追加してください。

- **extra の検査**: `validate_enabled_extras()`（`src/fast_domain/optional_dependencies.py`）。
  feature が optional extra に依存するなら、feature が有効なときに `require_extra("<extra>")` を
  呼ぶ分岐を追加します。新しい extra は、同じ module の `_EXTRA_MODULES` と `pyproject.toml` にも
  追加します。DB を使う feature は `database_backed_features` に加えます。加えると、設定された DB の
  driver の extra も検査されます。
- **auth の必須化**: `FastDomainConfig.validate_http_security()`（`src/fast_domain/config.py`）の
  `sensitive_features`。管理者向けの操作や情報を HTTP で公開する feature を加えます。加えると、
  その feature が有効で `config.auth.enable` が偽のとき、`create_app()` が `RuntimeError` で失敗します。
- **lifespan**: `load_lifecycle_hooks()`（`src/fast_domain/__init__.py`）。起動時や終了時の処理が
  必要な feature は、feature が有効なときに自分の lifespan を登録する分岐を追加します
  （`arq`、`tasks`、`errorlog`、`ai` がこの形です）。
- **app への取り付け**: `create_app()`（`src/fast_domain/__init__.py`）。middleware のように、app を
  作るときに取り付けるものは、ここで呼びます。`errorlog` は、有効なときに
  `install_errorlog(app, config.errorlog)` を呼びます。
- **alembic revision**: モデルを追加する feature は、`src/fast_domain/alembic/versions/` に revision を
  追加します。手順は [Migrations Guide](../migrations.md) を参照してください。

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

### Q: `router_paths` を設定したのに router が 1 つも登録されない

**A:** `router_paths` の package が `config.allowed_package_prefixes`（既定 `{"fast_domain."}`）の
範囲外だと、その package は discovery の失敗として扱われ、router が登録されません。
`discovery_strict` が `True` なら `DiscoveryStrictError` で起動が失敗し、`False` なら
範囲外の package 名を ERROR ログに出し、他の package の router だけを登録します。
ログに `No routers were registered ...` が出ている場合は 1 つも登録されていません。
hook で prefix を追加してください。

```python
config.router_paths = ["myapp.routes"]
config.allowed_package_prefixes.add("myapp.")
```

### Q: 重複排除が動作していない

**A:** リストを比較する際、順序と値が完全に一致する必要があります。

```python
# NG: 重複する値
config.router_paths = ["myapp.routes", "fast_domain.auth.api"]
config.allowed_package_prefixes.add("myapp.")
# とFeatureDeclaration で "fast_domain.auth.api" も宣言されていると...
config.get_router_paths()
# → ["myapp.routes", "fast_domain.auth.api", "fast_domain.info.api"]
# auth route の後発重複は除外される
```

## 📚 関連ドキュメント

- [Config Hook Guide](../config_hook.md) - 実行時カスタマイズ
- [Architecture Vision](../architecture_vision.md) - 全体設計
