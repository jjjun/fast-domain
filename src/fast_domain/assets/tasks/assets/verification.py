from repom.database import get_reusable_sync_transaction

from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
    serialize_verification_result,
)
from fast_domain.assets.tasks.assets.common import (
    _build_task_result,
    _parse_asset_ids,
    _parse_maintenance_mode,
)


def _execute_verify_assets(
    asset_ids: list[int] | None = None,
    *,
    limit: int | None = None,
    mode: str = "new",
    source: str = "scheduled",
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    force: bool = False,
) -> dict:
    with get_reusable_sync_transaction() as session:
        service = AssetVerificationService(session=session)
        results = service.verify_assets(
            asset_ids=asset_ids,
            limit=limit,
            mode=mode,
            source=source,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
        )

    return _build_task_result(
        mode=mode,
        results=results,
        status_groups={
            "verified_count": {"verified", "mismatch"},
            "failed_count": {"verification_failed"},
        },
        result_serializer=serialize_verification_result,
        extra={"requested_ids": asset_ids or []},
    )


def _execute_verify_assets_balanced(
    *,
    limit: int,
    source: str = "scheduled",
) -> dict:
    with get_reusable_sync_transaction() as session:
        service = AssetVerificationService(session=session)
        results = service.verify_assets_balanced(limit=limit, source=source)

    return _build_task_result(
        mode="balanced",
        results=results,
        status_groups={
            "processed_count": {"verified", "mismatch"},
            "failed_count": {"verification_failed"},
        },
        result_serializer=serialize_verification_result,
        extra={"requested_ids": []},
    )


def verify(c, asset_ids: str = None, limit: int = None, mode: str = "balanced"):
    """Verify audio and video metadata, optionally by explicit asset IDs."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    parsed_mode = _parse_maintenance_mode(mode, allow_balanced=True)
    if parsed_ids:
        return _execute_verify_assets(parsed_ids, mode="all", source="manual")
    resolved_limit = 100 if limit is None else limit
    if parsed_mode == "balanced":
        return _execute_verify_assets_balanced(limit=resolved_limit, source="manual")
    return _execute_verify_assets(limit=resolved_limit, mode=parsed_mode, source="manual")


def verify_failed(
    c,
    limit: int = 50,
    retry_after_days: int = None,
    max_retries: int = None,
    force: bool = False,
):
    """Retry failed asset verification records on a schedule."""
    return _execute_verify_assets(
        limit=limit,
        mode="failed",
        source="arq-cron",
        retry_after_days=retry_after_days,
        max_retries=max_retries,
        force=force,
    )
