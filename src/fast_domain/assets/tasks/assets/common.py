from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import AbstractContextManager
from typing import Any

from fast_domain.config import config as fast_domain_config

MAINTENANCE_MODES = {"new", "failed", "stale", "all"}
BALANCED_MAINTENANCE_MODES = MAINTENANCE_MODES | {"balanced"}


def _external_fetch_cron_timeout(batch_limit: int) -> float:
    return fast_domain_config.assets.external_fetch_deadline_seconds * batch_limit


def _parse_asset_ids(asset_ids: str) -> list[int]:
    if asset_ids is None or not str(asset_ids).strip():
        raise ValueError("asset_ids is required")

    parsed_ids: list[int] = []
    for raw_value in str(asset_ids).split(","):
        value = raw_value.strip()
        if not value:
            continue

        asset_id = int(value)
        if asset_id <= 0:
            raise ValueError("asset_ids must contain positive integers")
        parsed_ids.append(asset_id)

    if not parsed_ids:
        raise ValueError("asset_ids is required")

    return parsed_ids


def _parse_optional_asset_ids(asset_ids: str | None) -> list[int] | None:
    """Parse `asset_ids` when a task was given some; a blank value means none."""
    if asset_ids and str(asset_ids).strip():
        return _parse_asset_ids(asset_ids)
    return None


def _parse_mode(mode: str, valid_modes: Collection[str]) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in valid_modes:
        choices = ", ".join(sorted(valid_modes))
        raise ValueError(f"mode must be one of: {choices}")
    return normalized


def _parse_maintenance_mode(mode: str, *, allow_balanced: bool = False) -> str:
    return _parse_mode(
        mode,
        BALANCED_MAINTENANCE_MODES if allow_balanced else MAINTENANCE_MODES,
    )


def _count_by_status(
    results: Iterable[Any],
    status_groups: Mapping[str, Collection[str]],
) -> dict[str, int]:
    result_list = list(results)
    return {
        key: sum(1 for result in result_list if getattr(result, "status", None) in statuses)
        for key, statuses in status_groups.items()
    }


def _serialize_result_fields(result: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: getattr(result, field) for field in fields}


def _serialize_status_message_result(result: Any) -> dict[str, Any]:
    return _serialize_result_fields(result, ("asset_id", "status", "message"))


def _build_task_result(
    *,
    mode: str,
    results: Iterable[Any],
    status_groups: Mapping[str, Collection[str]],
    result_serializer: Callable[[Any], dict[str, Any]],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result_list = list(results)
    payload = dict(extra or {})
    payload["mode"] = mode
    payload.update(_count_by_status(result_list, status_groups))
    payload["results"] = [result_serializer(result) for result in result_list]
    return payload


def _run_maintenance_job(
    *,
    session_scope: Callable[[], AbstractContextManager[Any]],
    service_class: Callable[..., Any],
    call: Callable[[Any], Iterable[Any]],
    mode: str,
    status_groups: Mapping[str, Collection[str]],
    result_serializer: Callable[[Any], dict[str, Any]],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one service call inside a session scope and build the task result.

    The executor passes `session_scope` and `service_class` so that both are
    looked up in the executor's own module at call time. `status_groups` maps
    each counter of the result, in result order, to the statuses it counts; a
    status that is in no group is reported in `results` only. The result is
    built after the session scope is left.
    """
    with session_scope() as session:
        results = call(service_class(session=session))

    return _build_task_result(
        mode=mode,
        results=results,
        status_groups=status_groups,
        result_serializer=result_serializer,
        extra=extra,
    )
