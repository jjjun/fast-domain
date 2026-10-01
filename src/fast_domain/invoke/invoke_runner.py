from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
from typing import Any

from invoke import Task

from fast_domain import get_fast_domain_logger
from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
)
from fast_domain.invoke.loader import (
    _ensure_models_loaded_for_tasks,
    list_tasks_from_config,
)
from fast_domain.invoke.manager import TaskAlreadyRunningError
from fast_domain.invoke.service import (
    TaskNotApiEnabledError,
    TaskNotFoundError,
    execute_task_object,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    logging_capture = None
    try:
        from fast_domain.config import config
        from fast_domain.errorlog.capture import install_errorlog_logging

        get_fast_domain_logger(__name__)

        if config.errorlog.enable:
            logging_capture = install_errorlog_logging(config.errorlog)

        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        try:
            result = _execute_from_payload(payload)
        except (
            TaskAlreadyRunningError,
            TaskNotApiEnabledError,
            InvalidTaskExecutionParametersError,
        ) as exc:
            Path(args.output).write_text(
                json.dumps(_known_exception_to_payload(exc)),
                encoding="utf-8",
            )
            return 0

        Path(args.output).write_text(
            json.dumps(result.to_dict()),
            encoding="utf-8",
        )
        return 0
    finally:
        if logging_capture is not None:
            logging_capture.stop()


def _execute_from_payload(payload: dict[str, Any]):
    task_name = payload["task_name"]
    _ensure_models_loaded_for_tasks()
    task_obj = _resolve_task(payload)
    if task_obj is None:
        raise TaskNotFoundError(f"Task '{task_name}' not found")

    task_log_id_file = payload.get("task_log_id_file")

    def notify_task_log_id(task_log_id: int) -> None:
        if task_log_id_file:
            Path(task_log_id_file).write_text(str(task_log_id), encoding="utf-8")

    return execute_task_object(
        task_obj,
        task_name=task_name,
        kwargs=payload.get("kwargs") or {},
        require_api_enabled=bool(payload["require_api_enabled"]),
        tracking_mode=payload["tracking_mode"],
        task_log_id=payload.get("task_log_id"),
        task_log_id_callback=notify_task_log_id,
        task_log_option_json=payload.get("task_log_option_json"),
    )


def _resolve_task(payload: dict[str, Any]) -> Task | None:
    task_name = payload["task_name"]
    task_obj = _resolve_task_from_ref(payload)
    if task_obj is not None:
        return task_obj

    return dict(list_tasks_from_config()).get(task_name)


def _resolve_task_from_ref(payload: dict[str, Any]) -> Task | None:
    task_name = payload["task_name"]
    task_ref = payload.get("task_ref")
    if not isinstance(task_ref, dict):
        return None

    module_name = task_ref.get("module")
    body_qualname = task_ref.get("body_qualname")
    if not module_name or not body_qualname:
        return None

    try:
        module = importlib.import_module(module_name)
    except Exception:
        return None

    for attr_name in dir(module):
        attr = getattr(module, attr_name)
        if not isinstance(attr, Task):
            continue
        body = getattr(attr, "body", None)
        if (
            getattr(body, "__qualname__", None) == body_qualname
            and _task_ref_name_matches(attr, attr_name, task_name)
        ):
            return attr

    return None


def _task_ref_name_matches(task_obj: Task, attr_name: str, task_name: str) -> bool:
    requested_name = task_name.rsplit(".", 1)[-1]
    candidates = {
        attr_name,
        attr_name.replace("_", "-"),
    }

    declared_name = getattr(task_obj, "name", None)
    if declared_name:
        candidates.add(str(declared_name))
        candidates.add(str(declared_name).replace("_", "-"))

    return requested_name in candidates


def _known_exception_to_payload(exc: BaseException) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "exception": type(exc).__name__,
        "message": str(exc),
    }
    if isinstance(exc, InvalidTaskExecutionParametersError):
        payload["unknown_parameters"] = exc.unknown_parameters
        payload["allowed_parameters"] = exc.allowed_parameters
    return payload


if __name__ == "__main__":
    raise SystemExit(main())
