from datetime import datetime
from typing import Optional

from pydantic import Field
from repom import AsyncBaseRepository

from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.repom import FilterParams


class AssetItemJobLogFilterParams(FilterParams):
    """Filter parameters for GET /assets/job-logs."""

    asset_item_id: Optional[int] = Field(None, description="Filter by asset item id")
    kind: Optional[str] = Field(None, description="Filter by job kind")
    status: Optional[str] = Field(None, description="Filter by terminal outcome")
    source: Optional[str] = Field(None, description="Filter by trigger source")
    created_at_from: Optional[datetime] = Field(
        None,
        description="Include job logs with created_at greater than or equal to this date-time.",
    )
    created_at_to: Optional[datetime] = Field(
        None,
        description="Include job logs with created_at less than this date-time.",
    )


class AssetItemJobLogRepository(AsyncBaseRepository[AssetItemJobLogModel]):
    default_order_by = "id:desc"

    def _build_filters(self, params: Optional[AssetItemJobLogFilterParams]) -> list:
        if not params:
            return []

        filters = []
        if params.asset_item_id is not None:
            filters.append(self.model.asset_item_id == params.asset_item_id)
        if params.kind is not None:
            filters.append(self.model.kind == params.kind)
        if params.status is not None:
            filters.append(self.model.status == params.status)
        if params.source is not None:
            filters.append(self.model.source == params.source)
        if params.created_at_from is not None:
            filters.append(self.model.created_at >= params.created_at_from)
        if params.created_at_to is not None:
            filters.append(self.model.created_at < params.created_at_to)
        return filters
