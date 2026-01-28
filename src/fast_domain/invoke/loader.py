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

    task_directory が未設定の場合、config.root_path をデフォルトとして使用します。
    相対パスの場合は config.root_path からの絶対パスに変換されます。

    enable_tracking が True の場合、TrackedExecutor でラップした Program を返します。

    Returns:
        invoke.Collection または invoke.Program - タスクコレクション（tracking 有効時は Program）

    Note:
        Issue #011: モデルはタスクファイルのインポート前にロードする必要があります。
        タスクファイルがトップレベルで from models import User のようにインポートする場合、
        load_tasks_from_directory() → spec.loader.exec_module() の前にモデルロードが必要です。

    Example:
        # mine-py で config_hook を使って設定
        from fast_domain import config
        config.tasks.task_directory = "src/mine_py/tasks"  # 相対パス（root_path からの相対）
        config.tasks.recursive = True
        config.tasks.enable_tracking = True  # タスク追跡を有効化

        # fast-domain/tasks.py または mine-py/tasks.py
        from fast_domain.invoke import load_tasks_from_config
        ns = load_tasks_from_config()
    """
    from fast_domain import config

    # Issue #011: タスクファイルインポート前にモデルをロード
    _ensure_models_loaded_for_tasks()

    task_dir = _resolve_task_dir(config)
    if task_dir is None:
        return Collection()

    logger.info(f"Loading tasks from: {task_dir}")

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
