"""
Invoke タスクの自動読み込み機能
"""

from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import logging
from pathlib import Path
import sys
from typing import Iterator, Optional

from invoke import Collection, Program, Task

logger = logging.getLogger(__name__)


def _ensure_models_loaded_for_tasks() -> None:
    """
    Invoke タスク実行前にモデルをロード（Issue #011）

    タスクファイルがトップレベルで models をインポートする場合、
    spec.loader.exec_module() 前にモデルロードが必要です。

    Note:
        - タイミング: load_tasks_from_config() の最初に実行
        - コンテキスト: "invoke_tasks"
        - ログ: モデルロード完了を記録
    """
    try:
        from repom.utility import load_models
        load_models(context="invoke_tasks")
        logger.info("✅ Models loaded for Invoke tasks")
    except ImportError:
        logger.debug("repom not available, skipping model loading")
    except Exception as e:
        logger.warning(f"Failed to load models for Invoke tasks: {e}")


def load_tasks_from_config() -> Collection | Program:
    """
    fast-domain の config から invoke タスクを自動読み込み

    config.tasks の設定を使用してタスクを読み込みます。
    config_hook により、親プロジェクト（mine-py など）の設定を使用できます。

    **2つの読み込み方式:**
    1. **パッケージベース** (`task_packages` 指定時)
       - repom discovery を使用
       - セキュリティ検証あり
       - 複数パッケージ対応
       - 例: config.tasks.task_packages = ["myapp.tasks", "shared.tasks"]

    2. **ディレクトリベース** (`task_directory` 指定時、従来方式)
       - ファイルシステムから直接読み込み
       - 相対パス/絶対パス対応
       - 例: config.tasks.task_directory = "tasks"

    enable_tracking が True の場合、TrackedExecutor でラップした Program を返します。

    Returns:
        invoke.Collection または invoke.Program - タスクコレクション（tracking 有効時は Program）

    Note:
        Issue #011: モデルはタスクファイルのインポート前にロードする必要があります。

    Example:
        # パッケージベース（推奨）
        config.tasks.task_packages = ["myapp.tasks"]
        ns = load_tasks_from_config()

        # ディレクトリベース（従来方式）
        config.tasks.task_directory = "src/mine_py/tasks"
        ns = load_tasks_from_config()
    """
    from fast_domain import config

    # Issue #011: タスクファイルインポート前にモデルをロード
    _ensure_models_loaded_for_tasks()

    # パッケージベース（repom discovery を使用）
    task_packages = config.tasks.get_task_packages()
    if task_packages:
        logger.info(f"Loading tasks from {len(task_packages)} package(s): {task_packages}")
        collection = _load_tasks_from_packages(
            package_names=task_packages,
            namespace_name=config.tasks.namespace_name,
        )
    else:
        # ディレクトリベース（従来方式）
        task_dir = _resolve_task_dir(config)
        if task_dir is None:
            return Collection()

        logger.info(f"Loading tasks from directory: {task_dir}")
        collection = load_tasks_from_directory(
            directory=task_dir,
            recursive=config.tasks.recursive,
            namespace_name=config.tasks.namespace_name,
        )

    # タスク追跡が有効な場合は TrackedExecutor でラップ
    if config.tasks.enable_tracking:
        from fast_domain.invoke.executor import TrackedExecutor
        logger.info("Task tracking enabled, using TrackedExecutor")
        # Collection に config を保存（TrackedExecutor が参照する）
        collection._fast_domain_config = config
        return Program(namespace=collection, executor_class=TrackedExecutor)

    return collection


def _load_tasks_from_packages(
    package_names: list[str],
    namespace_name: Optional[str] = None,
) -> Collection:
    """
    repom discovery を使用してパッケージからタスクを読み込み

    Args:
        package_names: タスクパッケージ名のリスト
        namespace_name: 最上位の名前空間名（オプション）

    Returns:
        invoke.Collection - タスクコレクション

    Note:
        repom の import_from_packages() を使用してパッケージをインポートし、
        sys.modules から Task オブジェクトを収集します。
    """
    from repom._.discovery import import_from_packages

    # repom discovery を使用してパッケージをインポート
    failures = import_from_packages(
        package_names=package_names,
        allowed_prefixes={'fast_domain.', 'src.', 'app.', 'myapp.', 'mine_py.'},
        fail_on_error=False
    )

    # 失敗をログ出力
    if failures:
        for f in failures:
            logger.error(
                f"✗ Failed to import task package '{f.target}': {f.exception_type}: {f.message}",
                extra={"task_discovery_failure": f.to_dict()},
            )

    # 最上位のコレクション
    root_collection = Collection(namespace_name) if namespace_name else Collection()

    # sys.modules からインポート済みのモジュールを走査してタスクを収集
    task_count = 0
    for package_name in package_names:
        for module_name in list(sys.modules.keys()):
            if not module_name.startswith(package_name):
                continue

            module = sys.modules[module_name]
            if not hasattr(module, '__file__'):
                continue  # ビルトインモジュールはスキップ

            # モジュールからタスクを収集
            tasks_found = _collect_tasks(module)
            if not tasks_found:
                continue

            # モジュール名から名前空間を構築
            # 例: myapp.tasks.db → db
            relative_name = module_name.replace(package_name, '').lstrip('.')

            if relative_name:
                # サブモジュールの場合は名前空間を作成
                parts = relative_name.split('.')
                module_basename = parts[-1]
                sub_namespace = '.'.join(parts[:-1]) if len(parts) > 1 else None

                _add_tasks_to_collection(
                    root_collection=root_collection,
                    module_name=module_basename,
                    sub_namespace=sub_namespace,
                    tasks_found=tasks_found,
                )
            else:
                # パッケージのトップレベル（__init__.py）の場合
                for task_name, task_obj in tasks_found:
                    kebab_name = task_name.replace('_', '-')
                    root_collection.add_task(task_obj, name=kebab_name)

            task_count += len(tasks_found)
            logger.info(
                f"Loaded {len(tasks_found)} tasks from {module_name}: "
                f"{', '.join(t[0] for t in tasks_found)}"
            )

    logger.info(f"Package-based loading completed: {task_count} task(s) found")
    return root_collection


def _resolve_task_dir(config) -> Optional[Path]:
    # task_directory が未設定の場合は root_path を使用
    if not config.tasks.task_directory:
        if config.root_path:
            task_dir = Path(config.root_path)
            logger.info(f"task_directory not set, using root_path: {task_dir}")
            return task_dir

        logger.warning("config.tasks.task_directory and config.root_path are not set. No tasks loaded.")
        return None

    task_dir = Path(config.tasks.task_directory)

    # 相対パスの場合は絶対パスに変換（root_path からの相対）
    if not task_dir.is_absolute():
        if config.root_path:
            task_dir = Path(config.root_path) / task_dir
            logger.info(f"Resolved relative path to: {task_dir}")
        else:
            logger.warning(f"task_directory is relative but root_path is not set: {task_dir}")
            # root_path がない場合は現在のディレクトリからの相対パスとして扱う
            task_dir = Path.cwd() / task_dir

    return task_dir


def load_tasks_from_directory(
    directory: Path | str,
    recursive: bool = False,
    namespace_name: Optional[str] = None,
) -> Collection:
    """
    指定ディレクトリから invoke タスクを自動読み込み

    この関数は指定されたディレクトリ内の Python ファイルをスキャンし、
    @task デコレータで定義された invoke タスクを自動的に読み込みます。

    Args:
        directory: タスク定義ファイルがあるディレクトリ
        recursive: サブディレクトリも探索するか（デフォルト: False）
        namespace_name: 最上位の名前空間名（デフォルト: None）

    Returns:
        invoke.Collection - タスクコレクション

    Example:
        # mine-py/tasks.py
        from pathlib import Path
        from fast_domain.invoke import load_tasks_from_directory

        ns = load_tasks_from_directory(Path("src/mine_py/tasks"))

    タスクディレクトリ構造:
        src/mine_py/tasks/
        ├── cleanup.py      # cleanup.old-files, cleanup.temp-data
        ├── report.py       # report.generate, report.send
        └── backup.py       # backup.database, backup.files

    実行方法:
        poetry run invoke cleanup.old-files
        poetry run invoke report.generate
    """
    directory = Path(directory)

    if not directory.exists():
        logger.warning(f"Task directory does not exist: {directory}")
        return Collection()

    if not directory.is_dir():
        logger.warning(f"Path is not a directory: {directory}")
        return Collection()

    # 最上位のコレクション
    root_collection = Collection(namespace_name) if namespace_name else Collection()

    # .py ファイルを探索
    pattern = "**/*.py" if recursive else "*.py"

    for py_file in sorted(directory.glob(pattern)):
        # __init__.py や _ で始まるファイルをスキップ
        # tasks.py もスキップ（エントリーポイントファイル）
        if py_file.name.startswith("_") or py_file.name == "tasks.py":
            continue

        # モジュール名を生成
        relative_path = py_file.relative_to(directory)
        module_name = py_file.stem

        # サブディレクトリがある場合は namespace として使用
        sub_namespace = None
        if relative_path.parent != Path('.'):
            # サブディレクトリのパーツをドットで結合し、OS によらず同じ扱いにする
            sub_namespace = '.'.join(relative_path.parent.parts)

        relative_module_path = '.'.join(relative_path.with_suffix('').parts)

        try:
            # 動的インポート
            spec_name = f"_invoke_tasks_{relative_module_path}"
            spec = importlib.util.spec_from_file_location(spec_name, py_file)
            if not spec or not spec.loader:
                logger.warning(f"Failed to create module spec for {py_file}")
                continue

            with _temporary_module(spec) as module:
                tasks_found = _collect_tasks(module)

                if tasks_found:
                    _add_tasks_to_collection(
                        root_collection=root_collection,
                        module_name=module_name,
                        sub_namespace=sub_namespace,
                        tasks_found=tasks_found,
                    )

                    logger.info(
                        f"Loaded {len(tasks_found)} tasks from {py_file.name}: "
                        f"{', '.join(t[0] for t in tasks_found)}"
                    )
                else:
                    logger.debug(f"No tasks found in {py_file.name}")

        except Exception as e:
            logger.error(f"Failed to load tasks from {py_file}: {e}", exc_info=True)
            continue

    return root_collection


@contextmanager
def _temporary_module(spec: importlib.machinery.ModuleSpec) -> Iterator[object]:
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(spec.name, None)


def _collect_tasks(module: object) -> list[tuple[str, Task]]:
    tasks_found: list[tuple[str, Task]] = []

    for attr_name in dir(module):
        if attr_name.startswith('_'):
            continue

        attr = getattr(module, attr_name)

        if isinstance(attr, Task):
            tasks_found.append((attr_name, attr))

    return tasks_found


def _add_tasks_to_collection(
    *,
    root_collection: Collection,
    module_name: str,
    sub_namespace: Optional[str],
    tasks_found: list[tuple[str, Task]],
) -> None:
    file_collection = Collection()

    for task_name, task_obj in tasks_found:
        # タスク名をケバブケースに変換（snake_case -> kebab-case）
        kebab_name = task_name.replace('_', '-')
        file_collection.add_task(task_obj, name=kebab_name)

    if sub_namespace:
        # サブディレクトリがある場合
        # 例: subdir/cleanup.py -> subdir.cleanup
        current_collection = _ensure_namespace_collection(root_collection, sub_namespace)
        current_collection.add_collection(file_collection, name=module_name)
    else:
        # サブディレクトリがない場合
        # 例: cleanup.py -> cleanup
        root_collection.add_collection(file_collection, name=module_name)


def _ensure_namespace_collection(root_collection: Collection, namespace: str) -> Collection:
    current_collection = root_collection

    for part in namespace.split('.'):
        if part in current_collection.collections:
            current_collection = current_collection.collections[part]
            continue

        new_collection = Collection(part)
        current_collection.add_collection(new_collection)
        current_collection = new_collection

    return current_collection
