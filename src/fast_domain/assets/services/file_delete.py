from __future__ import annotations

import time
from pathlib import Path

DEFAULT_FILE_DELETE_RETRY_ATTEMPTS = 6
DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS = 0.25


def unlink_with_retry(
    file_path: Path,
    *,
    attempts: int = DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    delay_seconds: float = DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
) -> bool:
    """Retry transient file locks before surfacing a delete error."""
    retry_attempts = max(1, attempts)
    retry_delay = max(0.0, delay_seconds)

    for attempt in range(retry_attempts):
        try:
            file_path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            if attempt + 1 >= retry_attempts:
                raise
            time.sleep(retry_delay)

    return False
