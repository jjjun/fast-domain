from fastapi import APIRouter, Depends, Query
from repom.database import get_reusable_sync_transaction

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.errorlog.repository import ErrorLogFilterParams, ErrorLogRepository

router = APIRouter(prefix="/error_logs", tags=["Error logs"], dependencies=[Depends(get_current_user_with_role("admin"))])


@router.get("")
def list_error_logs(source: str | None = None, kind: str | None = None, min_status_code: int | None = Query(None, ge=100, le=599), max_status_code: int | None = Query(None, ge=100, le=599), limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), include_count: bool = True):
    params = ErrorLogFilterParams(source=source, kind=kind, min_status_code=min_status_code, max_status_code=max_status_code)
    with get_reusable_sync_transaction() as session:
        repo = ErrorLogRepository(session)
        result = {"items": [item.to_dict() for item in repo.find(params=params, limit=limit, offset=offset)], "limit": limit, "offset": offset}
        if include_count:
            result["total"] = repo.count_by_params(params)
        return result


@router.get("/{log_id}")
def get_error_log(log_id: int):
    with get_reusable_sync_transaction() as session:
        item = ErrorLogRepository(session).get_by_id(log_id)
        return {"found": item is not None, "log_id": log_id, "item": item.to_dict() if item else None}


ROUTERS = (router,)
