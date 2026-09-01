from datetime import datetime

from repom import BaseRepository

from fast_domain.errorlog.models import ErrorLog
from fast_domain.repom import FilterParams


class ErrorLogFilterParams(FilterParams):
    source: str | None = None
    kind: str | None = None
    min_status_code: int | None = None
    max_status_code: int | None = None
    created_at_from: datetime | None = None
    created_at_to: datetime | None = None


class ErrorLogRepository(BaseRepository[ErrorLog]):
    default_order_by = "id:desc"

    def __init__(self, session):
        super().__init__(ErrorLog, session)

    def _build_filters(self, params: ErrorLogFilterParams | None) -> list:
        if not params:
            return []
        filters = []
        for name in ("source", "kind"):
            value = getattr(params, name)
            if value is not None:
                filters.append(getattr(self.model, name) == value)
        if params.min_status_code is not None:
            filters.append(self.model.status_code >= params.min_status_code)
        if params.max_status_code is not None:
            filters.append(self.model.status_code <= params.max_status_code)
        if params.created_at_from is not None:
            filters.append(self.model.created_at >= params.created_at_from)
        if params.created_at_to is not None:
            filters.append(self.model.created_at < params.created_at_to)
        return filters
