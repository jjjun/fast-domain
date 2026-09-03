from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.youtube_download_cleanup import (
    YoutubeDownloadVariant,
    storage_path_for,
)


def _make_youtube(**overrides) -> AssetItemYoutubeModel:
    defaults = dict(
        asset_item_id=1,
        video_id="abc123xyz00",
        youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
    )
    defaults.update(overrides)
    return AssetItemYoutubeModel(**defaults)


def test_storage_path_for_download_variant():
    youtube = _make_youtube(download_storage_path="assets/youtube/combined.mp4")

    assert storage_path_for(youtube, YoutubeDownloadVariant.DOWNLOAD) == (
        "assets/youtube/combined.mp4"
    )


def test_storage_path_for_audio_variant():
    youtube = _make_youtube(download_audio_storage_path="assets/youtube/audio.m4a")

    assert storage_path_for(youtube, YoutubeDownloadVariant.AUDIO) == (
        "assets/youtube/audio.m4a"
    )


def test_storage_path_for_video_variant():
    youtube = _make_youtube(download_video_storage_path="assets/youtube/video.mp4")

    assert storage_path_for(youtube, YoutubeDownloadVariant.VIDEO) == (
        "assets/youtube/video.mp4"
    )


def test_storage_path_for_returns_none_when_unset():
    youtube = _make_youtube()

    assert storage_path_for(youtube, YoutubeDownloadVariant.DOWNLOAD) is None
