"""
Invoke タスクの自動読み込み機能
"""

from invoke import Collection, Task, Program
from pathlib import Path
import importlib.util
import sys
from typing import Optional
import logging

logger = logging.getLogger(__name__)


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

    # task_directory が未設定の場合は root_path を使用
    if not config.tasks.task_directory:
        if config.root_path:
            task_dir = Path(config.root_path)
            logger.info(f"task_directory not set, using root_path: {task_dir}")
        else:
            logger.warning("config.tasks.task_directory and config.root_path are not set. No tasks loaded.")
            return Collection()
    else:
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
            spec = importlib.util.spec_from_file_location(
                spec_name,
                py_file
            )

            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)

                # sys.modules に追加してインポート
                sys.modules[spec.name] = module
                spec.loader.exec_module(module)

                # モジュールから @task 関数を抽出
                tasks_found = []
                for attr_name in dir(module):
                    if attr_name.startswith('_'):
                        continue

                    attr = getattr(module, attr_name)

                    # invoke.Task のインスタンスか確認
                    if isinstance(attr, Task):
                        tasks_found.append((attr_name, attr))

                if tasks_found:
                    # タスクを含むコレクションを作成
                    file_collection = Collection()

                    for task_name, task_obj in tasks_found:
                        # タスク名をケバブケースに変換（snake_case -> kebab-case）
                        kebab_name = task_name.replace('_', '-')
                        file_collection.add_task(task_obj, name=kebab_name)

                    # namespace に追加
                    if sub_namespace:
                        # サブディレクトリがある場合
                        # 例: subdir/cleanup.py -> subdir.cleanup
                        namespace_parts = sub_namespace.split('.')
                        current_collection = root_collection

                        for part in namespace_parts:
                            # 既存の namespace があればそれを使用、なければ作成
                            if part in current_collection.collections:
                                current_collection = current_collection.collections[part]
                            else:
                                new_collection = Collection(part)
                                current_collection.add_collection(new_collection)
                                current_collection = new_collection

                        current_collection.add_collection(file_collection, name=module_name)
                    else:
                        # サブディレクトリがない場合
                        # 例: cleanup.py -> cleanup
                        root_collection.add_collection(file_collection, name=module_name)

                    logger.info(
                        f"Loaded {len(tasks_found)} tasks from {py_file.name}: "
                        f"{', '.join(t[0] for t in tasks_found)}"
                    )
                else:
                    logger.debug(f"No tasks found in {py_file.name}")

                # sys.modules から削除（クリーンアップ）
                # モジュールが登録されていない場合は無視
                if spec.name in sys.modules:
                    del sys.modules[spec.name]

        except Exception as e:
            logger.error(f"Failed to load tasks from {py_file}: {e}", exc_info=True)
            continue

    return root_collection
