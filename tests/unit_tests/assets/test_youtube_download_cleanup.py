import pytest

from fast_domain.assets.services.youtube_download_cleanup import (
    YoutubeDownloadVariant,
    storage_path_for,
)
from tests.fixtures.assets import make_youtube


@pytest.mark.parametrize(
    ("variant", "storage_field", "storage_path"),
    [
        pytest.param(
            YoutubeDownloadVariant.DOWNLOAD,
            "download_storage_path",
            "assets/youtube/combined.mp4",
            id="download",
        ),
        pytest.param(
            YoutubeDownloadVariant.AUDIO,
            "download_audio_storage_path",
            "assets/youtube/audio.m4a",
            id="audio",
        ),
        pytest.param(
            YoutubeDownloadVariant.VIDEO,
            "download_video_storage_path",
            "assets/youtube/video.mp4",
            id="video",
        ),
        pytest.param(YoutubeDownloadVariant.DOWNLOAD, None, None, id="unset-download"),
    ],
)
def test_storage_path_for_download_variant(variant, storage_field, storage_path):
    youtube = (
        make_youtube(**{storage_field: storage_path})
        if storage_field is not None
        else make_youtube()
    )

    assert storage_path_for(youtube, variant) == storage_path
