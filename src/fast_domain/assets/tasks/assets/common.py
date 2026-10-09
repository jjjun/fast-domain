from collections.abc import Callable, Iterable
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


def _parse_maintenance_mode(mode: str, *, allow_balanced: bool = False) -> str:
    normalized = (mode or "").strip().lower()
    valid_modes = BALANCED_MAINTENANCE_MODES if allow_balanced else MAINTENANCE_MODES
    if normalized not in valid_modes:
        choices = ", ".join(sorted(valid_modes))
        raise ValueError(f"mode must be one of: {choices}")
    return normalized


def _count_by_status(results: Iterable[Any], status_groups: dict[str, set[str]]) -> dict[str, int]:
    result_list = list(results)
    return {
        key: sum(1 for result in result_list if getattr(result, "status", None) in statuses)
        for key, statuses in status_groups.items()
    }


def _serialize_result_fields(result: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: getattr(result, field) for field in fields}


def _build_task_result(
    *,
    mode: str,
    results: Iterable[Any],
    status_groups: dict[str, set[str]],
    result_serializer: Callable[[Any], dict[str, Any]],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result_list = list(results)
    payload = dict(extra or {})
    payload["mode"] = mode
    payload.update(_count_by_status(result_list, status_groups))
    payload["results"] = [result_serializer(result) for result in result_list]
    return payload
