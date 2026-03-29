"""
Invoke タスクの自動読み込み機能
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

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

    **パッケージベース読み込み:**
    - repom discovery を使用
    - セキュリティ検証あり
    - 複数パッケージ対応
    - 例: config.tasks.task_packages = ["myapp.tasks", "shared.tasks"]

    enable_tracking が True の場合、TrackedExecutor でラップした Program を返します。

    Returns:
        invoke.Collection または invoke.Program - タスクコレクション（tracking 有効時は Program）

    Note:
        Issue #011: モデルはタスクファイルのインポート前にロードする必要があります。

    Example:
        config.tasks.task_packages = ["myapp.tasks"]
        ns = load_tasks_from_config()
    """
    from fast_domain.config import config

    # Issue #011: タスクファイルインポート前にモデルをロード
    _ensure_models_loaded_for_tasks()

    # パッケージベース（repom discovery を使用）
    task_packages = config.get_task_packages()
    if not task_packages:
        logger.warning("No task_packages configured. No tasks loaded.")
        return Collection()

    logger.info(f"Loading tasks from {len(task_packages)} package(s): {task_packages}")
    collection = _load_tasks_from_packages(
        package_names=task_packages,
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


def list_tasks_from_config() -> list[tuple[str, Task]]:
    from fast_domain.config import config

    _ensure_models_loaded_for_tasks()
    task_packages = config.get_task_packages()
    if not task_packages:
        return []

    return list_tasks_from_packages(
        package_names=task_packages,
        namespace_name=config.tasks.namespace_name,
    )


def list_tasks_from_packages(
    package_names: list[str],
    namespace_name: Optional[str] = None,
) -> list[tuple[str, Task]]:
    collection = _load_tasks_from_packages(
        package_names=package_names,
        namespace_name=namespace_name,
    )
    tasks_found: list[tuple[str, Task]] = []
    _collect_tasks_from_collection(collection, "", tasks_found)
    return tasks_found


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
        allowed_prefixes={'fast_domain.', 'src.', 'app.', 'myapp.', 'mine_py.', 'tasks', 'tests.'},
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


def _collect_tasks(module: object) -> list[tuple[str, Task]]:
    """モジュールから Task オブジェクトを収集"""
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
    """タスクをコレクションに追加（名前空間を考慮）"""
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
    """名前空間のネストしたコレクションを作成/取得"""
    current_collection = root_collection

    for part in namespace.split('.'):
        if part in current_collection.collections:
            current_collection = current_collection.collections[part]
            continue

        new_collection = Collection(part)
        current_collection.add_collection(new_collection)
        current_collection = new_collection

    return current_collection


def _collect_tasks_from_collection(
    collection: Collection,
    prefix: str,
    result: list[tuple[str, Task]],
) -> None:
    for task_name, task_obj in collection.tasks.items():
        full_name = f"{prefix}.{task_name}" if prefix else task_name
        result.append((full_name, task_obj))

    for namespace_name, sub_collection in collection.collections.items():
        new_prefix = f"{prefix}.{namespace_name}" if prefix else namespace_name
        _collect_tasks_from_collection(sub_collection, new_prefix, result)
