"""Safe exception handling helpers for asset services."""

import logging
from typing import NoReturn

from fast_domain.exceptions import ServiceError


def raise_asset_service_error(
    logger_name: str, message: str, exc: Exception
) -> NoReturn:
    """Log an internal failure and raise a message safe for API responses."""
    logging.getLogger(logger_name).exception(
        message,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    raise ServiceError(message) from exc
