from __future__ import annotations

from pathlib import Path

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.youtube_download_service import (
    YoutubeDownloadClientResult,
    YoutubeDownloadService,
)


class FakeDownloadClient:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls = []

    def download(self, youtube, *, mode, output_dir: Path):
        self.calls.append((youtube.asset_item_id, mode))
        if self.fail:
            raise RuntimeError("download failed")
        output_dir.mkdir(parents=True, exist_ok=True)
        if mode == YoutubeDownloadMode.AUDIO_ONLY:
            path = output_dir / "audio.m4a"
            path.write_bytes(b"audio bytes")
            return YoutubeDownloadClientResult(audio_path=path)
        path = output_dir / "download.mp4"
        path.write_bytes(b"video bytes")
        return YoutubeDownloadClientResult(download_path=path)


def _make_youtube_asset(
    db_test,
    *,
    download_requested: bool = True,
    download_mode: YoutubeDownloadMode = YoutubeDownloadMode.AUDIO_ONLY,
    download_status: YoutubeDownloadStatus = YoutubeDownloadStatus.NONE,
) -> AssetItemYoutubeModel:
    asset = AssetItemModel(
        title="YouTube Download",
        type=AssetType.YOUTUBE,
        identity_type="youtube_video_id",
        identity_key="abc123xyz00",
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
    )
    db_test.add(asset)
    db_test.flush()

    youtube = AssetItemYoutubeModel(
        asset_item_id=asset.id,
        video_id="abc123xyz00",
        youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
        channel_name="Test",
        duration_ms=1000,
        thumbnail_url="https://img.youtube.com/vi/abc123xyz00/hqdefault.jpg",
        download_requested=download_requested,
        download_mode=download_mode,
        download_status=download_status,
    )
    db_test.add(youtube)
    db_test.commit()
    return youtube


def test_youtube_download_service_stores_audio_file(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    youtube = _make_youtube_asset(db_test)
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_asset(youtube.asset_item_id)

    db_test.refresh(youtube)
    assert result.status == "downloaded"
    assert client.calls == [(youtube.asset_item_id, YoutubeDownloadMode.AUDIO_ONLY)]
    assert youtube.download_status == YoutubeDownloadStatus.DOWNLOADED
    assert youtube.download_audio_storage_path
    assert youtube.download_audio_size_bytes == len(b"audio bytes")
    stored = config.files.resolve_storage_path(config.data_path, youtube.download_audio_storage_path)
    assert stored.exists()
    assert stored.read_bytes() == b"audio bytes"


def test_youtube_download_service_skips_when_not_requested(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    youtube = _make_youtube_asset(db_test, download_requested=False)
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_asset(youtube.asset_item_id)

    assert result.status == "skipped_not_requested"
    assert client.calls == []


def test_youtube_download_service_records_failure(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    youtube = _make_youtube_asset(db_test)
    youtube_id = youtube.id

    service = YoutubeDownloadService(
        session=db_test,
        download_client=FakeDownloadClient(fail=True),
    )
    result = service.download_asset(youtube.asset_item_id)

    stored = db_test.get(AssetItemYoutubeModel, youtube_id)
    assert result.status == "failed"
    assert stored.download_status == YoutubeDownloadStatus.FAILED
    assert stored.download_retry_count == 1
    assert stored.download_attempted_at is not None
    assert stored.download_error == "download failed"
