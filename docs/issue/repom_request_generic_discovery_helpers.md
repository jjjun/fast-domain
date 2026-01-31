# repom への機能追加リクエスト: 汎用ディスカバリーヘルパー

## 概要

fast-domain のルーターローダーとタスクローダーで共通化できるパターンを repom に汎用ヘルパーとして追加してほしい。

これにより、fast-domain だけでなく、他のプロジェクトでも再利用可能な汎用的なディスカバリー機能を提供できます。

## 背景

fast-domain では以下の3つのローダーを持っています：

1. **モデルローダー**（repom が提供）
   - `auto_import_models_from_list()` - 複数パッケージ対応 ✅
   - セキュリティチェック（`allowed_prefixes`）✅
   - エラー集約は未実装

2. **ルーターローダー**（fast-domain が提供）
   - 複数パッケージ対応 ✅
   - エラー集約（`RouterDiscoveryFailure`, `RouterDiscoveryError`）✅
   - パッケージベース（`import_module()`）

3. **タスクローダー**（fast-domain が提供）
   - 単一ディレクトリのみ ❌
   - ファイルベース（`spec_from_file_location()`）
   - エラー集約は未実装

### 共通パターン

すべてのローダーで以下のパターンが共通しています：

1. **複数パスの正規化**
   - `str | list[str] | None` を `list[str]` に変換
   - カンマ区切り文字列のサポート

2. **エラーハンドリング**
   - 個別の失敗情報を構造化
   - 複数の失敗を集約して例外化

3. **セキュリティ**
   - 許可リスト（`allowed_prefixes`）による検証

## 要望: repom への追加機能

repom の `utility.py` に以下の汎用ヘルパーを追加してほしい。

### 1. normalize_paths() - パス正規化ヘルパー

**目的:** 文字列/リスト/カンマ区切りを統一的に処理

```python
def normalize_paths(
    paths: str | list[str] | None,
    separator: str = ','
) -> list[str]:
    """パス文字列を正規化してリストに変換
    
    文字列、リスト、カンマ区切り文字列のいずれでも受け入れ、
    常にリストとして返す。
    
    Args:
        paths: パス文字列、またはパスのリスト
        separator: 区切り文字（デフォルト: カンマ）
        
    Returns:
        正規化されたパスのリスト
        
    Example:
        >>> normalize_paths("path1,path2,path3")
        ['path1', 'path2', 'path3']
        
        >>> normalize_paths(["path1", "path2"])
        ['path1', 'path2']
        
        >>> normalize_paths("single_path")
        ['single_path']
        
        >>> normalize_paths(None)
        []
        
        >>> normalize_paths("  path1  , path2  ,  ")
        ['path1', 'path2']  # 空白除去、空文字列除外
    """
    if not paths:
        return []
    
    if isinstance(paths, str):
        if separator in paths:
            return [s.strip() for s in paths.split(separator) if s.strip()]
        return [paths]
    
    return list(paths)
```

**使用例（fast-domain 側）:**

```python
# fast-domain/config.py
from repom.utility import normalize_paths

class FastDomainConfig:
    def get_router_paths(self) -> list[str]:
        # repom のヘルパーを使用
        paths = normalize_paths(self.router_paths)
        
        # 自動追加ロジック
        if self.auth.enable:
            auth_router = "fast_domain.auth"
            if auth_router not in paths:
                paths.append(auth_router)
        
        return paths

class TaskConfig:
    def get_task_directories(self) -> list[str]:
        # repom のヘルパーを使用
        return normalize_paths(
            self.task_directories or self.task_directory
        )
```

### 2. DiscoveryFailure - 汎用失敗情報

**目的:** ルーター/タスク/モデルの読み込み失敗を統一的に記録

```python
from dataclasses import dataclass
from typing import Literal

@dataclass(frozen=True)
class DiscoveryFailure:
    """汎用的なディスカバリー失敗情報
    
    ルーター、タスク、モデルなど、あらゆる種類のディスカバリー失敗を
    構造化して記録するためのデータクラス。
    
    Attributes:
        target: 失敗したターゲット（パッケージ名、モジュール名、ディレクトリパス、ファイルパスなど）
        target_type: ターゲットの種類（"package", "module", "directory", "file"）
        exception_type: 発生した例外の型名
        message: エラーメッセージ
        
    Example:
        >>> failure = DiscoveryFailure(
        ...     target="myapp.routes",
        ...     target_type="package",
        ...     exception_type="ImportError",
        ...     message="No module named 'myapp.routes'"
        ... )
        >>> failure.to_dict()
        {
            'target': 'myapp.routes',
            'target_type': 'package',
            'exception_type': 'ImportError',
            'message': "No module named 'myapp.routes'"
        }
    """
    
    target: str
    target_type: Literal["package", "module", "directory", "file"]
    exception_type: str
    message: str
    
    def to_dict(self) -> dict[str, str]:
        """辞書形式に変換（ロギング用）"""
        return {
            "target": self.target,
            "target_type": self.target_type,
            "exception_type": self.exception_type,
            "message": self.message,
        }
```

**使用例（fast-domain 側）:**

```python
# fast-domain/routes.py
from repom.utility import DiscoveryFailure

try:
    routes_package = importlib.import_module(package_name)
except Exception as exc:
    failure = DiscoveryFailure(
        target=package_name,
        target_type="package",
        exception_type=type(exc).__name__,
        message=str(exc),
    )
    logger.error(
        f"✗ Failed to import package '{package_name}': {failure.exception_type}: {failure.message}",
        exc_info=True,
        extra={"discovery_failure": failure.to_dict()},
    )
    failures.append(failure)
```

### 3. DiscoveryError - 汎用エラー例外

**目的:** 複数の失敗を集約して例外として発生

```python
from typing import Sequence

class DiscoveryError(RuntimeError):
    """汎用的なディスカバリーエラー
    
    複数のディスカバリー失敗を集約して、単一の例外として発生させる。
    
    Attributes:
        failures: DiscoveryFailure のタプル
        
    Example:
        >>> failures = [
        ...     DiscoveryFailure("myapp.routes", "package", "ImportError", "Not found"),
        ...     DiscoveryFailure("myapp.api", "package", "ModuleNotFoundError", "No module"),
        ... ]
        >>> raise DiscoveryError(failures)
        DiscoveryError: Discovery failed with 2 error(s): package 'myapp.routes' failed with ImportError: Not found; package 'myapp.api' failed with ModuleNotFoundError: No module
    """
    
    def __init__(self, failures: Sequence[DiscoveryFailure]):
        self.failures = tuple(failures)
        message = self._build_message()
        super().__init__(message)
    
    def _build_message(self) -> str:
        """エラーメッセージを生成"""
        details = "; ".join(
            f"{failure.target_type} '{failure.target}' failed with "
            f"{failure.exception_type}: {failure.message}"
            for failure in self.failures
        )
        return f"Discovery failed with {len(self.failures)} error(s): {details}"
```

**使用例（fast-domain 側）:**

```python
# fast-domain/routes.py
from repom.utility import DiscoveryError, DiscoveryFailure

def _iter_configured_route_modules() -> Iterator[ModuleType]:
    failures: list[DiscoveryFailure] = []
    
    for package_name in router_paths:
        try:
            # インポート処理
            yield module
        except Exception as exc:
            failure = DiscoveryFailure(
                target=package_name,
                target_type="package",
                exception_type=type(exc).__name__,
                message=str(exc),
            )
            failures.append(failure)
    
    # すべての失敗を集約して例外化
    if failures:
        logger.error(
            "Router discovery encountered import failures",
            extra={"discovery_failures": [f.to_dict() for f in failures]},
        )
        raise DiscoveryError(failures)
```

### 4. validate_package_security() - セキュリティ検証

**目的:** パッケージ名のホワイトリスト検証（既存機能の拡張）

```python
def validate_package_security(
    package_name: str,
    allowed_prefixes: set[str],
    strict: bool = True
) -> None:
    """パッケージ名のセキュリティ検証
    
    許可されたプレフィックスで始まるパッケージのみを受け入れる。
    これにより、任意のコード実行を防ぐ。
    
    Args:
        package_name: 検証するパッケージ名
        allowed_prefixes: 許可されたプレフィックスのセット
        strict: 厳格モード（デフォルト: True）
                False の場合は警告のみ
        
    Raises:
        ValueError: パッケージが許可リストにない場合（strict=True）
        
    Example:
        >>> validate_package_security(
        ...     "myapp.routes",
        ...     allowed_prefixes={'myapp.', 'shared.', 'fast_domain.'}
        ... )
        # OK
        
        >>> validate_package_security(
        ...     "malicious.code",
        ...     allowed_prefixes={'myapp.', 'shared.'}
        ... )
        ValueError: Security: Package 'malicious.code' is not in allowed list
        
        >>> validate_package_security(
        ...     "malicious.code",
        ...     allowed_prefixes={'myapp.'},
        ...     strict=False
        ... )
        # 警告ログのみ
    """
    if not any(package_name.startswith(prefix) for prefix in allowed_prefixes):
        message = (
            f"Security: Package '{package_name}' is not in allowed list. "
            f"Allowed prefixes: {allowed_prefixes}"
        )
        
        if strict:
            raise ValueError(message)
        else:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(message)
```

**使用例（fast-domain 側）:**

```python
# fast-domain/routes.py
from repom.utility import validate_package_security

def _iter_configured_route_modules() -> Iterator[ModuleType]:
    allowed_prefixes = {'fast_domain.', 'src.', 'myapp.'}
    
    for package_name in router_paths:
        # セキュリティチェック
        validate_package_security(
            package_name,
            allowed_prefixes=allowed_prefixes,
            strict=False  # 警告のみ（互換性のため）
        )
        
        # インポート処理
        module = importlib.import_module(package_name)
        yield module
```

## 期待される効果

### 1. コードの重複削減

**Before（fast-domain 内に3箇所）:**
```python
# routes.py
if isinstance(self.router_paths, str):
    if ',' in self.router_paths:
        paths = [s.strip() for s in self.router_paths.split(',') if s.strip()]
    else:
        paths = [self.router_paths]
else:
    paths = list(self.router_paths)

# config.py (TaskConfig)
if isinstance(self.task_directories, str):
    if ',' in self.task_directories:
        return [s.strip() for s in self.task_directories.split(',') if s.strip()]
    else:
        return [self.task_directories]
else:
    return list(self.task_directories)

# invoke/loader.py
# 同様のコードが再び...
```

**After（repom のヘルパーを使用）:**
```python
# fast-domain 全体で統一
from repom.utility import normalize_paths

paths = normalize_paths(self.router_paths)
dirs = normalize_paths(self.task_directories)
```

### 2. エラーハンドリングの統一

**Before（fast-domain 内でバラバラ）:**
```python
# routes.py
@dataclass(frozen=True)
class RouterDiscoveryFailure:
    target: str
    target_type: Literal["package", "module"]
    # ...

class RouterDiscoveryError(RuntimeError):
    # ...

# invoke/loader.py
@dataclass(frozen=True)
class TaskDiscoveryFailure:  # 重複！
    target: str
    target_type: Literal["directory", "file"]
    # ...

class TaskDiscoveryError(RuntimeError):  # 重複！
    # ...
```

**After（repom で統一）:**
```python
# fast-domain 全体で repom のクラスを使用
from repom.utility import DiscoveryFailure, DiscoveryError

# ルーター、タスク、モデルすべてで同じクラスを使用
```

### 3. セキュリティ機能の共有

**Before（モデルローダーのみ）:**
```python
# repom/utility.py
# セキュリティチェックはモデルローダーだけ
```

**After（すべてのローダーで）:**
```python
# ルーターローダーでもセキュリティチェック
validate_package_security(package_name, allowed_prefixes)

# タスクローダーでもセキュリティチェック（将来的に）
validate_package_security(task_package, allowed_prefixes)
```

### 4. 再利用性

repom のヘルパーは fast-domain 以外のプロジェクトでも使えます：

```python
# 他のプロジェクト（mine-py など）
from repom.utility import normalize_paths, DiscoveryFailure, DiscoveryError

# プラグインローダー
plugin_paths = normalize_paths(config.plugin_paths)

# テンプレートローダー
template_dirs = normalize_paths(config.template_directories)
```

## 実装の優先度

### 高優先度（必須）

1. **normalize_paths()** ⭐⭐⭐
   - 最も使用頻度が高い
   - fast-domain の3箇所で即座に使える
   - 実装が簡単

2. **DiscoveryFailure / DiscoveryError** ⭐⭐⭐
   - エラーハンドリングの統一に必須
   - ログ出力の品質向上

### 中優先度（推奨）

3. **validate_package_security()** ⭐⭐
   - セキュリティ強化
   - 既存の `auto_import_models_by_package()` の機能を拡張

## 実装場所

すべて `submod/repom/repom/utility.py` に追加することを推奨します。

```python
# submod/repom/repom/utility.py

# 既存のインポートに追加
from dataclasses import dataclass
from typing import Literal, Sequence

# ... 既存の関数 ...

# ========================================
# 汎用ディスカバリーヘルパー（fast-domain から要望）
# ========================================

def normalize_paths(
    paths: str | list[str] | None,
    separator: str = ','
) -> list[str]:
    """パス文字列を正規化してリストに変換"""
    # 実装...

@dataclass(frozen=True)
class DiscoveryFailure:
    """汎用的なディスカバリー失敗情報"""
    # 実装...

class DiscoveryError(RuntimeError):
    """汎用的なディスカバリーエラー"""
    # 実装...

def validate_package_security(
    package_name: str,
    allowed_prefixes: set[str],
    strict: bool = True
) -> None:
    """パッケージ名のセキュリティ検証"""
    # 実装...
```

## テスト要件

repom 側で以下のテストを追加してほしい：

```python
# tests/unit_tests/test_utility.py

class TestNormalizePaths:
    def test_single_string(self):
        assert normalize_paths("path1") == ["path1"]
    
    def test_comma_separated(self):
        assert normalize_paths("path1,path2,path3") == ["path1", "path2", "path3"]
    
    def test_list(self):
        assert normalize_paths(["path1", "path2"]) == ["path1", "path2"]
    
    def test_none(self):
        assert normalize_paths(None) == []
    
    def test_strip_whitespace(self):
        assert normalize_paths("  path1  , path2  ,  ") == ["path1", "path2"]

class TestDiscoveryFailure:
    def test_to_dict(self):
        failure = DiscoveryFailure(
            target="myapp.routes",
            target_type="package",
            exception_type="ImportError",
            message="Not found"
        )
        assert failure.to_dict() == {
            "target": "myapp.routes",
            "target_type": "package",
            "exception_type": "ImportError",
            "message": "Not found"
        }

class TestDiscoveryError:
    def test_single_failure(self):
        failures = [
            DiscoveryFailure("myapp.routes", "package", "ImportError", "Not found")
        ]
        error = DiscoveryError(failures)
        assert "Discovery failed with 1 error(s)" in str(error)
    
    def test_multiple_failures(self):
        failures = [
            DiscoveryFailure("myapp.routes", "package", "ImportError", "Not found"),
            DiscoveryFailure("myapp.api", "package", "ModuleNotFoundError", "No module")
        ]
        error = DiscoveryError(failures)
        assert "Discovery failed with 2 error(s)" in str(error)

class TestValidatePackageSecurity:
    def test_allowed_package(self):
        # 例外が発生しないことを確認
        validate_package_security(
            "myapp.routes",
            allowed_prefixes={'myapp.', 'shared.'}
        )
    
    def test_disallowed_package_strict(self):
        with pytest.raises(ValueError) as exc:
            validate_package_security(
                "malicious.code",
                allowed_prefixes={'myapp.', 'shared.'},
                strict=True
            )
        assert "Security" in str(exc.value)
    
    def test_disallowed_package_non_strict(self, caplog):
        # 警告ログが出力されることを確認
        validate_package_security(
            "malicious.code",
            allowed_prefixes={'myapp.', 'shared.'},
            strict=False
        )
        assert "Security" in caplog.text
```

## fast-domain 側の移行計画

repom への追加完了後、fast-domain 側で以下の作業を行います：

### Phase 1: routes.py の移行

```python
# Before
@dataclass(frozen=True)
class RouterDiscoveryFailure:
    # ...

class RouterDiscoveryError(RuntimeError):
    # ...

# After
from repom.utility import DiscoveryFailure as RouterDiscoveryFailure  # エイリアス（互換性）
from repom.utility import DiscoveryError as RouterDiscoveryError

# または完全に置き換え
from repom.utility import DiscoveryFailure, DiscoveryError
```

### Phase 2: invoke/loader.py の移行

```python
# Before
# 独自のエラークラスを定義

# After
from repom.utility import DiscoveryFailure, DiscoveryError, normalize_paths
```

### Phase 3: config.py の移行

```python
# Before
def get_router_paths(self) -> list[str]:
    paths = []
    if self.router_paths:
        if isinstance(self.router_paths, str):
            # 長い分岐処理...

# After
from repom.utility import normalize_paths

def get_router_paths(self) -> list[str]:
    paths = normalize_paths(self.router_paths)
    # 自動追加ロジックのみ
```

## 追加の提案（オプション）

将来的に、以下の拡張も検討できます：

### 1. ディスカバリー結果のキャッシュ

```python
from functools import lru_cache

@lru_cache(maxsize=128)
def cached_discovery(
    package_name: str,
    cache_key: str
) -> list[ModuleType]:
    """ディスカバリー結果をキャッシュ"""
    # 実装...
```

### 2. 並列ディスカバリー

```python
from concurrent.futures import ThreadPoolExecutor

def parallel_discovery(
    package_names: list[str],
    max_workers: int = 4
) -> list[ModuleType]:
    """複数パッケージを並列処理"""
    # 実装...
```

### 3. ディスカバリーフック

```python
def discover_with_hooks(
    package_names: list[str],
    before_hook: Callable = None,
    after_hook: Callable = None
) -> list[ModuleType]:
    """フック可能なディスカバリー"""
    # 実装...
```

## まとめ

**優先度:**
1. `normalize_paths()` - 即座に使える、実装簡単
2. `DiscoveryFailure` / `DiscoveryError` - エラーハンドリング統一
3. `validate_package_security()` - セキュリティ強化

**期待される効果:**
- コード重複の削減（約150行削減予定）
- エラーハンドリングの統一
- セキュリティ機能の共有
- 他プロジェクトでの再利用性

**実装場所:**
- `submod/repom/repom/utility.py`

**テスト:**
- `tests/unit_tests/test_utility.py`

---

**作成日:** 2026-01-30  
**要望元:** fast-domain プロジェクト  
**担当者:** repom メンテナー
