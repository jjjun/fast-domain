from datetime import datetime

from repom import BaseRepository, gte_column, lt_column, lte_column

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
    field_to_column = {
        "source": ErrorLog.source,
        "kind": ErrorLog.kind,
        "min_status_code": gte_column(ErrorLog.status_code),
        "max_status_code": lte_column(ErrorLog.status_code),
        "created_at_from": gte_column(ErrorLog.created_at),
        "created_at_to": lt_column(ErrorLog.created_at),
    }

    def __init__(self, session):
        super().__init__(ErrorLog, session)

    def purge_older_than(self, cutoff: datetime) -> int:
        """Delete ErrorLog records created before cutoff."""
        return self.bulk_delete(filters=[self.model.created_at < cutoff])
