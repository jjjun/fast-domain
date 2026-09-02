"""YouTube download progress throttling and reset helpers.

Session-free pure mutation over `AssetItemYoutubeModel`, following the
`youtube_download_cleanup` / `youtube_download_request` precedent. Callers
own the session commit.
"""

from __future__ import annotations

from collections.abc import Callable

from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel

DEFAULT_MIN_INTERVAL_SECONDS = 2.0
DEFAULT_MIN_PERCENT_DELTA = 1.0


class YoutubeDownloadProgressThrottle:
    """Decide whether a yt-dlp progress update is worth persisting.

    A stage change always writes immediately; otherwise a write requires
    both `min_interval_seconds` to have elapsed and the percent to have
    moved by at least `min_percent_delta` since the last write.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float],
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        min_percent_delta: float = DEFAULT_MIN_PERCENT_DELTA,
    ) -> None:
        self._clock = clock
        self._min_interval_seconds = min_interval_seconds
        self._min_percent_delta = min_percent_delta
        self._last_written_at: float | None = None
        self._last_percent: float | None = None
        self._last_stage: str | None = None

    def should_write(self, percent: float, stage: str) -> bool:
        if stage != self._last_stage:
            return True
        if self._last_written_at is None or self._last_percent is None:
            return True
        elapsed = self._clock() - self._last_written_at
        percent_delta = abs(percent - self._last_percent)
        return elapsed >= self._min_interval_seconds and percent_delta >= self._min_percent_delta

    def record_write(self, percent: float, stage: str) -> None:
        self._last_written_at = self._clock()
        self._last_percent = percent
        self._last_stage = stage


def reset_youtube_download_progress(youtube: AssetItemYoutubeModel) -> None:
    """Clear the best-effort progress columns."""
    youtube.download_progress_percent = None
    youtube.download_progress_stage = None
    youtube.download_progress_updated_at = None
