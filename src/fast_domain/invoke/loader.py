"""
Invoke task loading utilities.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping
from typing import Optional

from basekit.discovery import DiscoveryFailure
from invoke import Collection, Task

from fast_domain.discovery import (
    load_models_for_discovery,
    raise_discovery_failures,
    split_prefix_violations,
)

logger = logging.getLogger(__name__)


_GroupedTaskModules = dict[str, list[tuple[str, object]]]

_BUILT_IN_ALLOWED_PACKAGE_PREFIXES = {
    "fast_domain.",
    "src.",
    "app.",
    "myapp.",
    "tasks",
    "tests.",
}


def _ensure_models_loaded_for_tasks() -> list[DiscoveryFailure]:
    """
    Load models before task discovery so task modules can import model types safely.
    """
    return load_models_for_discovery(context="invoke_tasks", logger=logger)


def load_task_collection_from_config() -> Collection:
    from fast_domain.config import config

    discovery_failures = _ensure_models_loaded_for_tasks()

    task_packages = config.get_task_packages()
    if not task_packages:
        logger.warning("No task_packages configured. No tasks loaded.")
        raise_discovery_failures(discovery_failures)
        return Collection()

    logger.debug("Loading tasks from %s package(s): %s", len(task_packages), task_packages)
    collection = _load_tasks_from_packages(
        package_names=task_packages,
        namespace_name=config.tasks.namespace_name,
        discovery_failures=discovery_failures,
    )
    raise_discovery_failures(discovery_failures)
    return collection


def load_tasks_from_config() -> Collection:
    """
    Load invoke tasks from the configured task packages.

    Returns the ``Collection`` with the runtime config attached as
    ``_fast_domain_config``. The return type does not depend on
    ``config.tasks.enable_tracking``, and this function does not choose an
    executor: the invoke CLI takes it from ``tasks.executor_class`` in
    ``invoke.yaml``.
    """
    from fast_domain.config import config

    collection = load_task_collection_from_config()
    collection._fast_domain_config = config
    return collection


def list_tasks_from_config() -> list[tuple[str, Task]]:
    from fast_domain.config import config

    discovery_failures = _ensure_models_loaded_for_tasks()
    task_packages = config.get_task_packages()
    if not task_packages:
        raise_discovery_failures(discovery_failures)
        return []

    collection = _load_tasks_from_packages(
        package_names=task_packages,
        namespace_name=config.tasks.namespace_name,
        discovery_failures=discovery_failures,
    )
    raise_discovery_failures(discovery_failures)
    tasks_found: list[tuple[str, Task]] = []
    _collect_tasks_from_collection(collection, "", tasks_found)
    return tasks_found


def list_tasks_from_packages(
    package_names: list[str],
    namespace_name: Optional[str] = None,
    *,
    discovery_failures: list[DiscoveryFailure] | None = None,
) -> list[tuple[str, Task]]:
    failures = discovery_failures if discovery_failures is not None else []
    collection = _load_tasks_from_packages(
        package_names=package_names,
        namespace_name=namespace_name,
        discovery_failures=failures,
    )
    if discovery_failures is None:
        raise_discovery_failures(failures)
    tasks_found: list[tuple[str, Task]] = []
    _collect_tasks_from_collection(collection, "", tasks_found)
    return tasks_found


def _load_tasks_from_packages(
    package_names: list[str],
    namespace_name: Optional[str] = None,
    *,
    discovery_failures: list[DiscoveryFailure] | None = None,
) -> Collection:
    from basekit.discovery import import_from_packages

    from fast_domain.config import config

    normalized_package_names = _normalize_task_package_names(package_names)
    allowed_prefixes = (
        _BUILT_IN_ALLOWED_PACKAGE_PREFIXES | config.allowed_package_prefixes
    )
    # basekit raises ValueError for a package outside allowed_prefixes, which
    # would bypass the strict/lenient handling below.
    importable_package_names, failures = split_prefix_violations(
        normalized_package_names, allowed_prefixes
    )
    failures.extend(
        import_from_packages(
            package_names=importable_package_names,
            allowed_prefixes=allowed_prefixes,
            fail_on_error=False,
        )
    )

    if failures:
        if config.discovery_strict:
            if discovery_failures is None:
                raise_discovery_failures(failures)
            discovery_failures.extend(failures)
        else:
            for f in failures:
                logger.error(
                    f"Failed to import task package '{f.target}': {f.exception_type}: {f.message}",
                    extra={"task_discovery_failure": f.to_dict()},
                )

    root_collection = Collection(namespace_name) if namespace_name else Collection()
    grouped_modules = _group_modules_by_task_package(importable_package_names)

    task_count = 0
    for package_name, modules in grouped_modules.items():
        for module_name, module in modules:
            if not hasattr(module, "__file__"):
                continue

            if getattr(module, "__fast_domain_skip_task_collection__", False):
                continue

            tasks_found = _collect_tasks(module)
            if not tasks_found:
                continue

            if not module_name.startswith(package_name):
                continue
            relative_name = module_name[len(package_name) :].lstrip(".")

            if relative_name:
                parts = relative_name.split(".")
                module_basename = parts[-1]
                sub_namespace = ".".join(parts[:-1]) if len(parts) > 1 else None

                _add_tasks_to_collection(
                    root_collection=root_collection,
                    module_name=module_basename,
                    sub_namespace=sub_namespace,
                    tasks_found=tasks_found,
                )
            else:
                for task_name, task_obj in tasks_found:
                    kebab_name = task_name.replace("_", "-")
                    root_collection.add_task(task_obj, name=kebab_name)

            task_count += len(tasks_found)
            logger.debug(
                "Loaded %s tasks from %s: %s",
                len(tasks_found),
                module_name,
                ", ".join(t[0] for t in tasks_found),
            )

    logger.debug("Package-based loading completed: %s task(s) found", task_count)
    return root_collection


def _group_modules_by_task_package(
    package_names: list[str],
    *,
    modules: Mapping[str, object] | None = None,
) -> _GroupedTaskModules:
    normalized_package_names = _normalize_task_package_names(package_names)
    grouped_modules: _GroupedTaskModules = {
        package_name: [] for package_name in normalized_package_names
    }
    if not grouped_modules:
        return grouped_modules

    package_name_set = set(normalized_package_names)
    module_items = sys.modules.items() if modules is None else modules.items()

    for module_name, module in module_items:
        for package_name in _matching_task_packages(module_name, package_name_set):
            grouped_modules[package_name].append((module_name, module))

    return grouped_modules


def _normalize_task_package_names(package_names: list[str]) -> list[str]:
    normalized_package_names: list[str] = []
    seen: set[str] = set()

    for package_name in package_names:
        normalized_package_name = package_name.strip().rstrip(".")
        if not normalized_package_name or normalized_package_name in seen:
            continue
        normalized_package_names.append(normalized_package_name)
        seen.add(normalized_package_name)

    return normalized_package_names


def _matching_task_packages(
    module_name: str,
    package_name_set: set[str],
) -> list[str]:
    matches: list[str] = []
    current_name = module_name

    while True:
        if current_name in package_name_set:
            matches.append(current_name)

        if "." not in current_name:
            break

        current_name = current_name.rsplit(".", 1)[0]

    matches.reverse()
    return matches


def _collect_tasks(module: object) -> list[tuple[str, Task]]:
    tasks_found: list[tuple[str, Task]] = []
    module_name = getattr(module, "__name__", None)

    for attr_name in dir(module):
        if attr_name.startswith("_"):
            continue

        attr = getattr(module, attr_name)

        if isinstance(attr, Task) and _is_task_declared_in_module(attr, module_name):
            tasks_found.append((attr_name, attr))

    return tasks_found


def _is_task_declared_in_module(task_obj: Task, module_name: str | None) -> bool:
    declaring_module = getattr(
        task_obj,
        "__fast_domain_declaring_module__",
        getattr(task_obj.body, "__module__", None),
    )
    return declaring_module == module_name


def _add_tasks_to_collection(
    *,
    root_collection: Collection,
    module_name: str,
    sub_namespace: Optional[str],
    tasks_found: list[tuple[str, Task]],
) -> None:
    file_collection = Collection()

    for task_name, task_obj in tasks_found:
        kebab_name = task_name.replace("_", "-")
        file_collection.add_task(task_obj, name=kebab_name)

    if sub_namespace:
        current_collection = _ensure_namespace_collection(root_collection, sub_namespace)
        _add_or_merge_collection(current_collection, file_collection, module_name)
    else:
        _add_or_merge_collection(root_collection, file_collection, module_name)


def _ensure_namespace_collection(root_collection: Collection, namespace: str) -> Collection:
    current_collection = root_collection

    for part in namespace.split("."):
        if part in current_collection.collections:
            current_collection = current_collection.collections[part]
            continue

        new_collection = Collection(part)
        current_collection.add_collection(new_collection)
        current_collection = new_collection

    return current_collection


def _add_or_merge_collection(
    parent_collection: Collection,
    child_collection: Collection,
    name: str,
) -> None:
    if name not in parent_collection.collections:
        parent_collection.add_collection(child_collection, name=name)
        return

    existing = parent_collection.collections[name]

    for task_name, task_obj in child_collection.tasks.items():
        existing.add_task(task_obj, name=task_name)

    for nested_name, nested_collection in child_collection.collections.items():
        _add_or_merge_collection(existing, nested_collection, nested_name)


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
