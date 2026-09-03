"""API package for fast_domain.assets."""

from .items import router as items_router
from .job_logs import router as job_logs_router
from .links import router as links_router
from .media import router as media_router
from .tags import router as tags_router
from .youtube import router as youtube_router

ROUTERS = (
    items_router,
    youtube_router,
    links_router,
    tags_router,
    media_router,
    job_logs_router,
)

__all__ = ["ROUTERS"]
