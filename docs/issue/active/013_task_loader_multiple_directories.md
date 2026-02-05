# Issue #013: タスクローダーの複数ディレクトリ対応

## ステータス
- **作成日**: 2026-01-30
- **更新日**: 2026-01-31
- **優先度**: 中
- **複雑度**: 低（repom discovery により簡潔化）
- **状態**: 実装中（Phase 1 完了）

## 🎉 重要な変更（2026-01-31）

repom に **汎用 discovery インフラ**が追加されたため、実装が大幅に簡潔化されました！

### 既に完了した統合

1. **routes.py** → repom discovery に移行完了 ✅
   - `RouterDiscoveryFailure` → `DiscoveryFailure`（エイリアス）
   - `RouterDiscoveryError` → `DiscoveryError`（エイリアス）
   - 約100行のコードを削減

2. **invoke/loader.py** → パッケージ指定オプション追加 ✅
   - `config.tasks.task_packages` 追加（パッケージベース）
   - `config.tasks.task_directory` 維持（ディレクトリベース、後方互換性）
   - repom の `import_from_packages()` を使用

### 新しいアプローチ

**従来の計画:**
- 独自に複数ディレクトリ対応を実装
- エラーハンドリングを独自に構築

**新しいアプローチ:**
- repom の `discovery.py` を活用
- `normalize_paths()`, `DiscoveryFailure`, `DiscoveryError` を再利用
- コード量が大幅に削減

## 問題説明

現在、invoke タスクローダーは1つのディレクトリからのみタスクを読み込めます。
`config.tasks.task_directory` は単一の文字列しか指定できず、複数のディレクトリからタスクを読み込むことができません。

一方、ルーター検出機能は `config.router_paths` で複数のパッケージパスを指定できます。
これと同等の機能をタスクローダーにも実装し、開発者体験を統一したいです。

### 現状の制限

```python
# 現在: 単一ディレクトリのみ
config.tasks.task_directory = "tasks"  # ✅ OK

# 現在: 複数ディレクトリは不可
config.tasks.task_directory = ["tasks", "src/fast_domain/scripts/tasks"]  # ❌ エラー
```

### 期待される動作

```python
# 複数ディレクトリ指定（ルーターと同じ API）
config.tasks.task_directories = ["tasks", "src/fast_domain/scripts/tasks", "automation"]

# または動的に追加
config.tasks.add_task_directory("custom_tasks")

# すべてのディレクトリからタスクをマージして読み込み
ns = load_tasks_from_config()
```

## 要件

### 必須要件

1. **複数ディレクトリ対応**
   - `task_directories: str | list[str] | None` の追加
- カンマ区切り文字列も受け入れる（例: `"tasks,src/fast_domain/scripts/tasks"`）
   - 各ディレクトリから読み込んだタスクを単一の Collection にマージ

2. **後方互換性の維持**
   - 既存の `task_directory` プロパティも継続サポート（deprecated として）
   - 既存コードが動作し続けること

3. **便利メソッドの追加**
   - `get_task_directories() -> list[str]`: すべてのタスクディレクトリを取得
   - `add_task_directory(path: str) -> None`: ディレクトリを動的に追加

4. **エラーハンドリング強化**
   - ディレクトリが存在しない場合の警告
   - タスクファイル読み込み失敗時の詳細ログ
   - ルーターと同様の構造化エラー（`TaskDiscoveryFailure`）

### オプション要件

1. **共通化の検討**
   - ルーター検出とタスクローダーの共通パターンを抽出
   - エラーハンドリングのベースクラス作成
   - ログ出力の統一

2. **タスク名の衝突検出**
   - 複数ディレクトリから同名タスクが読み込まれた場合の警告
   - 優先順位ルールの明確化（最初に見つかったものを使用）

3. **パフォーマンス最適化**
   - 大量のタスクファイルがある場合の読み込み時間短縮
   - キャッシュ機構の検討（将来的に）

## 実装プラン

### Phase 1: TaskConfig の拡張（優先度: 高）

**実装内容:**

```python
# src/fast_domain/config.py

@dataclass
class TaskConfig:
    """Invoke タスク統合の設定"""
    
    # 新設（推奨）
    task_directories: str | list[str] | None = field(default=None)
    
    # 既存（deprecated だが後方互換性のため残す）
    task_directory: str | None = field(default="tasks")
    
    recursive: bool = field(default=True)
    namespace_name: str | None = field(default=None)
    enable_tracking: bool = field(default=True)
    enable_message_logging: bool = field(default=True)
    check_duplicate: bool = field(default=True)
    block_without_psutil: bool = field(default=True)
    
    def get_task_directories(self) -> list[str]:
        """複数のタスクディレクトリを取得
        
        task_directories が設定されている場合はそれを使用、
        未設定の場合は task_directory を使用。
        
        Returns:
            タスクディレクトリパスのリスト
        """
        # task_directories が優先
        if self.task_directories:
            if isinstance(self.task_directories, str):
                if ',' in self.task_directories:
                    return [s.strip() for s in self.task_directories.split(',') if s.strip()]
                else:
                    return [self.task_directories]
            else:
                return list(self.task_directories)
        
        # フォールバック: task_directory を使用
        if self.task_directory:
            return [self.task_directory]
        
        return []
    
    def add_task_directory(self, path: str) -> None:
        """タスクディレクトリを動的に追加
        
        Args:
            path: 追加するディレクトリパス（相対または絶対）
            
        Example:
            config.tasks.add_task_directory("custom_tasks")
            config.tasks.add_task_directory("src/fast_domain/scripts/automation")
        """
        if not self.task_directories:
            self.task_directories = [path]
            return
        
        if isinstance(self.task_directories, str):
            if ',' in self.task_directories:
                self.task_directories = [s.strip() for s in self.task_directories.split(',')]
            else:
                self.task_directories = [self.task_directories]
        
        if path not in self.task_directories:
            self.task_directories.append(path)
```

**変更点:**
- `task_directories` フィールド追加
- `get_task_directories()` メソッド追加
- `add_task_directory()` メソッド追加
- router_paths と同じ API パターンを踏襲

**テスト:**
- `test_get_task_directories_single_string()`
- `test_get_task_directories_list()`
- `test_get_task_directories_comma_separated()`
- `test_add_task_directory()`
- `test_fallback_to_task_directory()`

### Phase 2: loader.py の修正（優先度: 高）

**実装内容:**

```python
# src/fast_domain/invoke/loader.py

def load_tasks_from_config() -> Collection | Program:
    """fast-domain の config から invoke タスクを自動読み込み
    
    config.tasks.get_task_directories() を使用して、
    複数のディレクトリからタスクを読み込みます。
    """
    from fast_domain import config

    # Issue #011: タスクファイルインポート前にモデルをロード
    _ensure_models_loaded_for_tasks()

    task_dirs = _resolve_task_directories(config)
    if not task_dirs:
        logger.warning("No task directories configured. No tasks loaded.")
        return Collection()

    logger.info(f"Loading tasks from {len(task_dirs)} director(y/ies): {task_dirs}")

    # 複数ディレクトリからタスクをマージ
    collection = _load_tasks_from_multiple_directories(
        directories=task_dirs,
        recursive=config.tasks.recursive,
        namespace_name=config.tasks.namespace_name,
    )

    # タスク追跡が有効な場合は TrackedExecutor でラップ
    if config.tasks.enable_tracking:
        from fast_domain.invoke.executor import TrackedExecutor
        logger.info("Task tracking enabled, using TrackedExecutor")
        collection._fast_domain_config = config
        return Program(namespace=collection, executor_class=TrackedExecutor)

    return collection


def _resolve_task_directories(config) -> list[Path]:
    """設定から複数のタスクディレクトリを解決
    
    Returns:
        解決された絶対パスのリスト
    """
    task_dirs_str = config.tasks.get_task_directories()
    
    if not task_dirs_str:
        # フォールバック: root_path を使用
        if config.root_path:
            logger.info(f"No task directories set, using root_path: {config.root_path}")
            return [Path(config.root_path)]
        
        logger.warning("No task directories and root_path are not set. No tasks loaded.")
        return []
    
    resolved_dirs = []
    
    for task_dir_str in task_dirs_str:
        task_dir = Path(task_dir_str)
        
        # 相対パスの場合は絶対パスに変換
        if not task_dir.is_absolute():
            if config.root_path:
                task_dir = Path(config.root_path) / task_dir
                logger.debug(f"Resolved relative path to: {task_dir}")
            else:
                logger.warning(f"task_directory is relative but root_path is not set: {task_dir}")
                task_dir = Path.cwd() / task_dir
        
        # ディレクトリの存在確認
        if not task_dir.exists():
            logger.warning(f"Task directory does not exist: {task_dir}")
            continue
        
        if not task_dir.is_dir():
            logger.warning(f"Path is not a directory: {task_dir}")
            continue
        
        resolved_dirs.append(task_dir)
    
    return resolved_dirs


def _load_tasks_from_multiple_directories(
    directories: list[Path],
    recursive: bool = False,
    namespace_name: Optional[str] = None,
) -> Collection:
    """複数のディレクトリからタスクを読み込み、単一の Collection にマージ
    
    Args:
        directories: タスクディレクトリのリスト
        recursive: サブディレクトリも探索するか
        namespace_name: 最上位の名前空間名
        
    Returns:
        マージされた Collection
    """
    # 最上位のコレクション
    root_collection = Collection(namespace_name) if namespace_name else Collection()
    
    for directory in directories:
        logger.info(f"Loading tasks from: {directory}")
        
        # 各ディレクトリからタスクを読み込み
        dir_collection = load_tasks_from_directory(
            directory=directory,
            recursive=recursive,
            namespace_name=None,  # マージするので個別の namespace は不要
        )
        
        # タスクをマージ（名前衝突チェック付き）
        _merge_collections(root_collection, dir_collection, source_dir=directory)
    
    return root_collection


def _merge_collections(
    target: Collection,
    source: Collection,
    source_dir: Path,
) -> None:
    """タスクコレクションをマージ（名前衝突を検出）
    
    Args:
        target: マージ先の Collection
        source: マージ元の Collection
        source_dir: ソースディレクトリ（ログ用）
    """
    # サブコレクション（名前空間）をマージ
    for name, sub_collection in source.collections.items():
        if name in target.collections:
            logger.debug(f"Merging namespace '{name}' from {source_dir}")
            _merge_collections(target.collections[name], sub_collection, source_dir)
        else:
            target.add_collection(sub_collection, name=name)
    
    # タスクをマージ
    for name, task in source.tasks.items():
        if name in target.tasks:
            logger.warning(
                f"Task name conflict: '{name}' already exists. "
                f"Skipping task from {source_dir}"
            )
            continue
        
        target.add_task(task, name=name)
```

**変更点:**
- 複数ディレクトリの解決ロジック
- タスクのマージ処理
- 名前衝突の検出と警告

**テスト:**
- `test_load_from_multiple_directories()`
- `test_task_name_conflict_warning()`
- `test_directory_not_exists_warning()`
- `test_relative_path_resolution_multiple_dirs()`

### Phase 3: エラーハンドリング強化（優先度: 中）

**実装内容:**

```python
# src/fast_domain/invoke/loader.py

@dataclass(frozen=True)
class TaskDiscoveryFailure:
    """タスク読み込み失敗の構造化情報"""
    
    target: str  # ディレクトリまたはファイルパス
    target_type: Literal["directory", "file"]
    exception_type: str
    message: str
    
    def to_dict(self) -> dict[str, str]:
        return {
            "target": self.target,
            "target_type": self.target_type,
            "exception_type": self.exception_type,
            "message": self.message,
        }


class TaskDiscoveryError(RuntimeError):
    """タスク読み込みエラー（複数の失敗を集約）"""
    
    def __init__(self, failures: Sequence[TaskDiscoveryFailure]):
        self.failures = tuple(failures)
        message = self._build_message()
        super().__init__(message)
    
    def _build_message(self) -> str:
        details = "; ".join(
            f"{failure.target_type} '{failure.target}' failed with "
            f"{failure.exception_type}: {failure.message}"
            for failure in self.failures
        )
        return f"Task discovery failed with {len(self.failures)} error(s): {details}"
```

**変更点:**
- ルーター検出と同じエラーハンドリングパターン
- 失敗情報を構造化して記録
- 詳細なログ出力

**テスト:**
- `test_task_discovery_failure_dataclass()`
- `test_task_discovery_error_aggregation()`

### Phase 4: テストとドキュメント（優先度: 高）

**テストファイル:**
- `tests/unit_tests/invoke/test_loader_multiple_dirs.py` (新規)
- `tests/unit_tests/test_config.py` (既存に追加)

**ドキュメント更新:**
- [docs/guides/invoke/loader.md](../../../docs/guides/invoke/loader.md) - 複数ディレクトリの使い方
- [docs/guides/invoke/configuration.md](../../../docs/guides/invoke/configuration.md) - TaskConfig の新プロパティ
- [docs/guides/invoke/README.md](../../../docs/guides/invoke/README.md) - 概要と例

**マイグレーションガイド:**
- 既存の `task_directory` から `task_directories` への移行手順
- 非推奨警告の追加（将来的に）

## 完了基準

### 必須

- [ ] `TaskConfig.task_directories` プロパティ追加
- [ ] `TaskConfig.get_task_directories()` メソッド実装
- [ ] `TaskConfig.add_task_directory()` メソッド実装
- [ ] `load_tasks_from_config()` の複数ディレクトリ対応
- [ ] タスクのマージ処理実装
- [ ] 名前衝突の検出と警告
- [ ] 後方互換性テスト（既存の `task_directory` が動作）
- [ ] 新機能のユニットテスト（カバレッジ80%以上）
- [ ] ドキュメント更新（loader.md, configuration.md, README.md）
- [ ] 全テストが成功（202+ テスト）

### オプション

- [ ] エラーハンドリングの共通化（`DiscoveryFailure` ベースクラス）
- [ ] パフォーマンステスト（大量タスク読み込み）
- [ ] 非推奨警告の追加（`task_directory` 使用時）

## 技術的な考慮事項

### 共通化の可否

**結論: 完全な共通化は困難**

| 側面 | タスクローダー | ルーター検出 | 共通化可否 |
|------|--------------|------------|----------|
| 検索対象 | ファイルシステム（.py） | Pythonパッケージ | ❌ 異なる |
| インポート方法 | spec_from_file_location | import_module | ❌ 異なる |
| 名前空間 | ディレクトリ構造 | パッケージ名 | ❌ 異なる |
| エラー構造 | TaskDiscoveryFailure | RouterDiscoveryFailure | ✅ 共通化可能 |
| ログパターン | 詳細ログ | 詳細ログ | ✅ 共通化可能 |

**部分的な共通化:**
- エラーハンドリングのベースクラス
- ログ出力ユーティリティ
- 設定パターン（`get_*_paths()`, `add_*_path()`）

### パフォーマンスへの影響

- 複数ディレクトリからの読み込みは順次処理（シンプル）
- 将来的に並列化を検討（必要な場合）
- タスク名の衝突チェックは O(n)（許容範囲）

### セキュリティ

- ディレクトリトラバーサルのチェック（既存の実装を維持）
- シンボリックリンクのハンドリング（既存の実装を維持）

## 関連ドキュメント

- [Invoke タスクランナー統合ガイド](../../../docs/guides/invoke/README.md)
- [タスクローダーガイド](../../../docs/guides/invoke/loader.md)
- [設定ガイド](../../../docs/guides/invoke/configuration.md)
- [ルーター検出実装](../../../src/fast_domain/routes.py) - 参考実装

## 依存関係

- **repom**: モデルロード（既存の `_ensure_models_loaded_for_tasks()` を継続使用）
- **invoke**: Collection, Program, Task（既存の使用方法を維持）
- **fast_domain.config**: TaskConfig, FastDomainConfig

## 実装の影響範囲

### 変更が必要なファイル

1. `src/fast_domain/config.py` - TaskConfig の拡張
2. `src/fast_domain/invoke/loader.py` - 複数ディレクトリ対応
3. `src/fast_domain/invoke/__init__.py` - エクスポート（必要に応じて）

### 影響を受けるファイル

- `tasks.py` - 変更不要（既存のまま動作）
- `tests/unit_tests/invoke/test_loader.py` - 新しいテストケース追加
- `tests/unit_tests/test_config.py` - TaskConfig の新プロパティテスト追加

### 影響を受けないファイル

- `src/fast_domain/invoke/executor.py` - 変更不要
- `src/fast_domain/invoke/models.py` - 変更不要
- `src/fast_domain/invoke/repository.py` - 変更不要
- `src/fast_domain/invoke/routes.py` - 変更不要
- `src/fast_domain/invoke/schemas.py` - 変更不要

## リスク評価

| リスク | 影響 | 確率 | 対策 |
|--------|------|------|------|
| 後方互換性の破壊 | 高 | 低 | 既存の `task_directory` を維持、テスト強化 |
| タスク名の衝突 | 中 | 中 | 警告ログを出力、最初に見つかったものを使用 |
| パフォーマンス低下 | 低 | 低 | 順次処理で十分、必要に応じて並列化 |
| テストの複雑化 | 中 | 中 | 既存テストを維持、段階的に新テスト追加 |

## 参考: router_paths の実装

```python
# config.py (既存実装)
router_paths: str | list[str] | None = field(default=None)

def get_router_paths(self) -> list[str]:
    paths = []
    if self.router_paths:
        if isinstance(self.router_paths, str):
            if ',' in self.router_paths:
                paths = [s.strip() for s in self.router_paths.split(',') if s.strip()]
            else:
                paths = [self.router_paths]
        else:
            paths = list(self.router_paths)
    
    # 自動追加ロジック
    if self.auth.enable:
        auth_router = "fast_domain.auth"
        if auth_router not in paths:
            paths.append(auth_router)
    
    return paths

def add_router_path(self, path: str) -> None:
    if not self.router_paths:
        self.router_paths = [path]
        return
    
    if isinstance(self.router_paths, str):
        if ',' in self.router_paths:
            self.router_paths = [s.strip() for s in self.router_paths.split(',')]
        else:
            self.router_paths = [self.router_paths]
    
    if path not in self.router_paths:
        self.router_paths.append(path)
```

**タスクローダーも同じパターンを踏襲**

## 次のステップ

1. Phase 1 の実装（TaskConfig 拡張）
2. Phase 2 の実装（loader.py 修正）
3. テスト作成と実行
4. ドキュメント更新
5. mine-py での実地テスト
6. Phase 3 の実装（エラーハンドリング強化、オプション）

---

**最終更新:** 2026-01-30  
**実装予定バージョン:** 0.2.0
