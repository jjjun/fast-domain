from repom.database import get_reusable_sync_transaction

from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
    serialize_verification_result,
)
from fast_domain.assets.tasks.assets.common import (
    _parse_maintenance_mode,
    _parse_optional_asset_ids,
    _run_maintenance_job,
)

# The statuses that the verification counters count, and the counters of a
# verification result in result order. A status that is in neither group is in
# no counter.
_VERIFICATION_DONE = frozenset({"verified", "mismatch"})
_VERIFICATION_FAILED = frozenset({"verification_failed"})

_VERIFICATION_COUNTS = {
    "verified_count": _VERIFICATION_DONE,
    "failed_count": _VERIFICATION_FAILED,
}
_VERIFICATION_BALANCED_COUNTS = {
    "processed_count": _VERIFICATION_DONE,
    "failed_count": _VERIFICATION_FAILED,
}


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
    return _run_maintenance_job(
        session_scope=get_reusable_sync_transaction,
        service_class=AssetVerificationService,
        call=lambda service: service.verify_assets(
            asset_ids=asset_ids,
            limit=limit,
            mode=mode,
            source=source,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
        ),
        mode=mode,
        status_groups=_VERIFICATION_COUNTS,
        result_serializer=serialize_verification_result,
        extra={"requested_ids": asset_ids or []},
    )


def _execute_verify_assets_balanced(
    *,
    limit: int,
    source: str = "scheduled",
) -> dict:
    return _run_maintenance_job(
        session_scope=get_reusable_sync_transaction,
        service_class=AssetVerificationService,
        call=lambda service: service.verify_assets_balanced(limit=limit, source=source),
        mode="balanced",
        status_groups=_VERIFICATION_BALANCED_COUNTS,
        result_serializer=serialize_verification_result,
        extra={"requested_ids": []},
    )


def verify(c, asset_ids: str = None, limit: int = None, mode: str = "balanced"):
    """Verify audio and video metadata, optionally by explicit asset IDs."""
    parsed_ids = _parse_optional_asset_ids(asset_ids)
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
