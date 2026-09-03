from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.youtube_download_progress import (
    YoutubeDownloadProgressThrottle,
    reset_youtube_download_progress,
)


class _FakeClock:
    def __init__(self, start: float = 0.0):
        self._now = start

    def advance(self, delta: float) -> None:
        self._now += delta

    def __call__(self) -> float:
        return self._now


def test_throttle_writes_first_event_immediately():
    clock = _FakeClock()
    throttle = YoutubeDownloadProgressThrottle(clock=clock)

    assert throttle.should_write(10.0, "audio") is True


def test_throttle_suppresses_five_events_within_half_a_second_to_one_write():
    clock = _FakeClock()
    throttle = YoutubeDownloadProgressThrottle(clock=clock)
    writes = 0

    for _ in range(5):
        if throttle.should_write(10.0, "audio"):
            writes += 1
            throttle.record_write(10.0, "audio")
        clock.advance(0.1)

    assert writes == 1


def test_throttle_writes_after_interval_elapses_with_percent_movement():
    clock = _FakeClock()
    throttle = YoutubeDownloadProgressThrottle(clock=clock)
    throttle.should_write(10.0, "audio")
    throttle.record_write(10.0, "audio")

    clock.advance(5.0)

    assert throttle.should_write(11.0, "audio") is True


def test_throttle_withholds_write_before_the_five_second_floor_elapses():
    clock = _FakeClock()
    throttle = YoutubeDownloadProgressThrottle(clock=clock)
    throttle.should_write(10.0, "audio")
    throttle.record_write(10.0, "audio")

    clock.advance(4.9)

    assert throttle.should_write(15.0, "audio") is False


def test_throttle_withholds_write_when_percent_has_not_moved_enough():
    clock = _FakeClock()
    throttle = YoutubeDownloadProgressThrottle(clock=clock)
    throttle.should_write(10.0, "audio")
    throttle.record_write(10.0, "audio")

    clock.advance(5.0)

    assert throttle.should_write(10.5, "audio") is False


def test_throttle_writes_immediately_on_stage_change_even_within_interval():
    clock = _FakeClock()
    throttle = YoutubeDownloadProgressThrottle(clock=clock)
    throttle.should_write(90.0, "audio")
    throttle.record_write(90.0, "audio")

    clock.advance(0.1)

    assert throttle.should_write(0.0, "video") is True


def test_reset_youtube_download_progress_clears_all_three_fields():
    youtube = AssetItemYoutubeModel(
        asset_item_id=1,
        video_id="abc123xyz00",
        youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
        download_progress_percent=42.0,
        download_progress_stage="video",
    )

    reset_youtube_download_progress(youtube)

    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None
